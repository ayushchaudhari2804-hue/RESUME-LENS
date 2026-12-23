"""Resume tailoring API, private summary history and exports; no stored source files."""
import base64
import hashlib
import io
import json
import os
import secrets
from datetime import datetime, timezone

import pymupdf as fitz
from flask import Blueprint, abort, current_app, flash, jsonify, redirect, render_template, request, send_file, session, url_for
from flask_login import current_user, login_required
from itsdangerous import BadSignature, URLSafeTimedSerializer
from sqlalchemy import select, func
from sqlalchemy.exc import SQLAlchemyError

from accounts import ResumeOptimization, db, limited
from tailor_documents import ParsedDocument, DocumentError, LayoutError
from tailor_keywords import target_keywords, score, candidates, ai_plan

tailor = Blueprint('tailor', __name__, url_prefix='/tailor')


def ai_configured():
    return bool(os.getenv('OPENAI_API_KEY') and os.getenv('OPENAI_MODEL'))


def serializer():
    return URLSafeTimedSerializer(current_app.secret_key, salt='resumelens-tailor-v1')


def owner():
    if current_user.is_authenticated:
        return f'user:{current_user.id}'
    if 'tailor_guest' not in session:
        session['tailor_guest'] = secrets.token_urlsafe(24)
    return 'guest:'+session['tailor_guest']


def upload():
    file = request.files.get('resume')
    if not file or not file.filename:
        raise DocumentError('Choose a PDF or DOCX resume.')
    return ParsedDocument(file.read(), file.filename)


def snapshot(doc, keywords, edits):
    return score(doc.final_text({}),keywords), score(doc.final_text(edits),keywords)


def new_record(doc, role, mode, keywords, before, after, edits):
    if not current_user.is_authenticated:
        return None
    record=ResumeOptimization(user_id=current_user.id,source_format=doc.kind,
        role=role, mode=mode, keywords=keywords, before_score=before['score'],
        after_score=after['score'],before_matched=before['matched'],
        after_matched=after['matched'],edit_count=len(edits))
    db.session.add(record)
    db.session.commit()
    return record.id


def owned_record(id):
    if not 1 <= id <= 2147483647:
        abort(404)
    return db.one_or_404(select(ResumeOptimization).where(
        ResumeOptimization.id==id, ResumeOptimization.user_id==current_user.id))


def persist_final(context, before, after, edits):
    if not current_user.is_authenticated or context['history_id'] is None:
        return False
    record=db.session.scalar(select(ResumeOptimization).where(
        ResumeOptimization.id==context['history_id'],ResumeOptimization.user_id==current_user.id))
    if record is None:
        return False
    record.before_score=before['score']
    record.after_score=after['score']
    record.before_matched=before['matched']
    record.after_matched=after['matched']
    record.edit_count=len(edits)
    record.updated_at=datetime.now(timezone.utc).replace(tzinfo=None)
    try:
        db.session.commit()
    except SQLAlchemyError:
        db.session.rollback()
        current_app.logger.warning('Could not update tailoring summary.')
        return False
    return True


@tailor.get('/')
def index():
    return render_template('tailor.html',ai_configured=ai_configured())


@tailor.post('/generate')
def generate():
    doc=None
    try:
        job=request.form.get('job','').strip()
        kind=request.form.get('kind','description')
        extra=request.form.get('extra','').strip()
        if kind not in ('title','description') or not 1 <= len(job) <= 6000 or len(extra)>1500 or '\x00' in job+extra:
            raise DocumentError('Enter a job title or description (up to 6,000 characters).')
        doc=upload()
        keywords,role=target_keywords(job,kind,extra)
        edits=candidates(doc.units,keywords)
        mode='rule'
        warnings=[]
        if request.form.get('ai')=='yes':
            if not ai_configured():
                warnings.append('AI is not configured. Rule-based optimization used.')
            else:
                try:
                    if limited('tailor_ai',5):
                        warnings.append('AI request limit reached. Rule-based optimization used.')
                    else:
                        # AI chooses safe alternatives and can extract job-grounded keywords.
                        ai_keywords, ai_edits=ai_plan(job,doc.units,keywords,edits)
                        # New grounded keywords may enable additional deterministic expansions.
                        expanded=candidates(doc.units,ai_keywords)
                        edits={**{k:v for k,v in expanded.items() if k not in edits},
                               **{k:expanded.get(k,v) for k,v in ai_edits.items()}}
                        keywords=ai_keywords
                        mode='ai'
                except Exception:
                    db.session.rollback()
                    current_app.logger.warning('Optional tailoring AI unavailable.')
                    warnings.append('AI personalization unavailable. Rule-based optimization used.')
        if not keywords:
            warnings.append('No target keywords recognized. Enter specific required skills in the extra keywords field or paste a detailed job description.')
        if kind=='title':
            warnings.append('Title-only matching uses a generic role profile and recognized keywords, not a specific employer posting.')
        before,after=snapshot(doc,keywords,edits)
        history_id=None
        if current_user.is_authenticated:
            try:
                history_id=new_record(doc,role,mode,keywords,before,after,edits)
            except SQLAlchemyError:
                db.session.rollback()
                current_app.logger.warning('Could not save tailoring summary.')
                warnings.append('Your draft is ready, but history could not be saved.')
        token=serializer().dumps({'owner':owner(),'sha':hashlib.sha256(doc.raw).hexdigest(),
                                  'kind':doc.kind,'keywords':keywords,'history_id':history_id})
        return jsonify(units=doc.units,edits=edits,keywords=keywords,before=before,after=after,
                       mode=mode,warnings=warnings,kind=doc.kind,role=role,token=token,saved=history_id is not None)
    except DocumentError as exc:
        return jsonify(error=str(exc)),400
    finally:
        if doc:
            doc.close()


def parse_draft():
    try:
        token=request.form.get('token','')
        context=serializer().loads(token,max_age=2*60*60)
        if context['owner']!=owner():
            raise DocumentError('This draft belongs to another session. Generate a new draft.')
        edits=json.loads(request.form.get('edits','{}'))
    except (BadSignature,ValueError,KeyError,TypeError) as exc:
        if isinstance(exc,DocumentError):
            raise
        raise DocumentError('Your draft expired or is invalid. Generate it again.') from exc
    doc=upload()
    try:
        if hashlib.sha256(doc.raw).hexdigest()!=context['sha'] or doc.kind!=context['kind']:
            raise DocumentError('Choose the same original document used to generate this draft.')
        edits=doc.validate_edits(edits)
        return doc,context,edits
    except Exception:
        doc.close()
        raise


@tailor.post('/save')
@login_required
def save():
    doc=None
    try:
        if request.form.get('reviewed')!='yes':
            raise DocumentError('Confirm that you reviewed the edits for factual accuracy.')
        doc,context,edits=parse_draft()
        before,after=snapshot(doc,context['keywords'],edits)
        if not persist_final(context,before,after,edits):
            return jsonify(error='Could not save your final summary. Generate a new draft or try again.'),409
        return jsonify(saved=True,after=after)
    except DocumentError as exc:
        return jsonify(error=str(exc)),400
    finally:
        if doc: doc.close()


@tailor.post('/download/<fmt>')
def download(fmt):
    doc=None
    try:
        if fmt not in ('pdf','docx'):
            abort(404)
        if request.form.get('reviewed')!='yes':
            raise DocumentError('Confirm that you reviewed the edits for factual accuracy.')
        doc,context,edits=parse_draft()
        data,layout=doc.export(fmt,edits,request.form.get('reflow')=='yes')
        mime='application/pdf' if fmt=='pdf' else 'application/vnd.openxmlformats-officedocument.wordprocessingml.document'
        response=send_file(io.BytesIO(data),mimetype=mime,as_attachment=True,
                           download_name=f'resumelens-tailored.{fmt}',max_age=0)
        response.headers['X-ResumeLens-Layout']=layout
        before,after=snapshot(doc,context['keywords'],edits)
        response.headers['X-ResumeLens-History']='saved' if persist_final(context,before,after,edits) else 'not-saved'
        return response
    except LayoutError as exc:
        return jsonify(error=str(exc),layout_warning=True),422
    except DocumentError as exc:
        return jsonify(error=str(exc)),400
    except Exception:
        current_app.logger.warning('Tailored export could not be generated.')
        return jsonify(error='Export could not be generated. Shorten the edits or try another format.'),400
    finally:
        if doc: doc.close()


@tailor.post('/preview')
def preview():
    """Render a selected original or edited PDF page as an inert PNG."""
    doc=None
    try:
        doc,context,edits=parse_draft()
        if doc.kind!='pdf':
            raise DocumentError('Visual page preview is available for PDF. DOCX uses the live text preview.')
        page=request.form.get('page',1,type=int)
        if request.form.get('original')=='yes':
            data=doc.raw
            layout='original'
        else:
            data,layout=doc.export('pdf',edits,request.form.get('reflow')=='yes')
        with fitz.open(stream=data,filetype='pdf') as pdf:
            if not 1 <= page <= len(pdf):
                raise DocumentError('That preview page is not available.')
            pix=pdf[page-1].get_pixmap(matrix=fitz.Matrix(1.15,1.15),alpha=False)
            if pix.width*pix.height>9_000_000:
                raise DocumentError('Preview page is too large.')
            return jsonify(image=base64.b64encode(pix.tobytes('png')).decode('ascii'),
                           pages=len(pdf),page=page,layout=layout)
    except LayoutError as exc:
        return jsonify(error=str(exc),layout_warning=True),422
    except DocumentError as exc:
        return jsonify(error=str(exc)),400
    except Exception:
        return jsonify(error='Could not render that preview.'),400
    finally:
        if doc: doc.close()


@tailor.get('/history')
@login_required
def history():
    query=select(ResumeOptimization).where(ResumeOptimization.user_id==current_user.id).order_by(
        ResumeOptimization.created_at.desc(),ResumeOptimization.id.desc())
    total=db.session.scalar(select(func.count(ResumeOptimization.id)).where(ResumeOptimization.user_id==current_user.id))
    page=max(1,min(request.args.get('page',1,type=int),max(1,(total+9)//10)))
    return render_template('tailor_history.html',history=db.paginate(query,page=page,per_page=10,error_out=False))


@tailor.get('/history/<int:record_id>')
@login_required
def detail(record_id):
    return render_template('tailor_history.html',record=owned_record(record_id))


@tailor.post('/history/<int:record_id>/delete')
@login_required
def delete(record_id):
    db.session.delete(owned_record(record_id))
    try:
        db.session.commit()
        flash('Optimization summary deleted.','success')
    except SQLAlchemyError:
        db.session.rollback()
        flash('Could not delete the summary. Try again.','error')
    return redirect(url_for('tailor.history'),code=303)
