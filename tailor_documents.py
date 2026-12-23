"""Bounded local parsing and document exports. No app-managed source files are retained."""
import difflib
import io
import re
import zipfile
from collections import Counter
from pathlib import PurePosixPath

import pymupdf as fitz
from lxml import etree
from docx import Document
from docx.shared import Pt, RGBColor

MAX_UPLOAD = 5 * 1024 * 1024
MAX_UNITS = 500
MAX_TEXT = 60000
W = '{http://schemas.openxmlformats.org/wordprocessingml/2006/main}'
XMLSPACE = '{http://www.w3.org/XML/1998/namespace}space'
BASE_FONTS = {
    'Helvetica': 'helv', 'Helvetica-Bold': 'hebo', 'Helvetica-Oblique': 'heit',
    'Helvetica-BoldOblique': 'hebi', 'Times-Roman': 'tiro', 'Times-Bold': 'tibo',
    'Times-Italic': 'tiit', 'Times-BoldItalic': 'tibi', 'Courier': 'cour',
    'Courier-Bold': 'cobo', 'Courier-Oblique': 'coit', 'Courier-BoldOblique': 'cobi',
}


class DocumentError(ValueError):
    pass


class LayoutError(DocumentError):
    pass


def parse_xml(raw):
    return etree.fromstring(raw, parser=etree.XMLParser(resolve_entities=False, no_network=True,
                                                      load_dtd=False, huge_tree=False))


def safe_name(name):
    return (name.replace('\\', '/').rsplit('/', 1)[-1].replace('\x00', '')[:180]
            or 'resume')


def _style(p):
    # Preview approximates explicit run styling. Original DOCX export retains all XML styling.
    r = p.find(W + 'r')
    props = r.find(W + 'rPr') if r is not None else None
    style = {'size': 11, 'bold': False, 'italic': False, 'color': '#20243c'}
    if props is not None:
        size = props.find(W + 'sz')
        if size is not None:
            try:
                style['size'] = max(7, min(28, int(size.get(W + 'val')) / 2))
            except (TypeError, ValueError):
                pass
        style['bold'] = props.find(W + 'b') is not None
        style['italic'] = props.find(W + 'i') is not None
        color = props.find(W + 'color')
        if color is not None and re.fullmatch('[0-9A-Fa-f]{6}', color.get(W + 'val', '')):
            style['color'] = '#' + color.get(W + 'val')
    return style


class ParsedDocument:
    def __init__(self, raw, name):
        if not raw or len(raw) > MAX_UPLOAD:
            raise DocumentError('Choose a non-empty PDF or DOCX file up to 5 MB.')
        self.raw, self.name = raw, safe_name(name)
        self.kind = self.name.rsplit('.', 1)[-1].lower()
        self.units, self.refs, self.roots, self.font_cache = [], {}, {}, {}
        self.text_size=0
        self.pdf = None
        try:
            if self.kind == 'docx':
                self._read_docx()
            elif self.kind == 'pdf':
                self._read_pdf()
            else:
                raise DocumentError('Choose a PDF or DOCX resume.')
            if not self.units or not any(u['text'].strip() for u in self.units):
                raise DocumentError('No editable text was found. Use a text-based PDF or DOCX; scanned PDFs need OCR first.')
            if len(self.units) > MAX_UNITS or sum(len(u['text']) for u in self.units) > MAX_TEXT:
                raise DocumentError('This document is too long. Use a resume with at most 500 text blocks and 60,000 characters.')
        except Exception:
            self.close()
            raise

    def close(self):
        if self.pdf is not None:
            self.pdf.close()

    def _add(self, text, ref, editable, style, location):
        if not text.strip():
            return
        self.text_size += len(text)
        if len(self.units)>=MAX_UNITS or self.text_size>MAX_TEXT:
            raise DocumentError('This document is too long (500 text blocks or 60,000 characters).')
        uid = str(len(self.units) + 1)
        self.units.append({'id': uid, 'text': text, 'editable': bool(editable and len(text)<=2500),
                           'style': style, 'location': location})
        self.refs[uid] = ref

    def _read_docx(self):
        try:
            with zipfile.ZipFile(io.BytesIO(self.raw)) as z:
                entries = z.infolist()
                names = [x.filename for x in entries]
                if len(entries) > 1000 or len(names) != len(set(names)) or sum(x.file_size for x in entries) > 30*1024*1024:
                    raise DocumentError('This DOCX archive is too complex or too large.')
                if any(x.flag_bits & 1 or x.filename.startswith('/') or '\\' in x.filename or
                       '..' in PurePosixPath(x.filename).parts for x in entries):
                    raise DocumentError('Unsupported DOCX archive.')
                if 'word/document.xml' not in names or '[Content_Types].xml' not in names:
                    raise DocumentError('That file is not a valid DOCX document.')
                if any('vbaproject' in n.lower() or '/embeddings/' in n.lower() or
                       '/activex/' in n.lower() for n in names):
                    raise DocumentError('Documents with macros or embedded executable objects are not supported.')
                for n in names:
                    if n.endswith('.rels'):
                        root = parse_xml(z.read(n))
                        for rel in root:
                            if rel.get('TargetMode', '').lower() == 'external':
                                target = rel.get('Target', '')
                                if not (rel.get('Type','').endswith('/hyperlink') and target.lower().startswith(('https://','http://','mailto:'))):
                                    raise DocumentError('Remove external linked objects from the DOCX before uploading.')
                parts = ['word/document.xml'] + sorted(n for n in names if re.fullmatch(r'word/(header|footer)\d+\.xml', n))
                for part in parts:
                    root = parse_xml(z.read(part))
                    self.roots[part] = root
                    if root.xpath('//*[local-name()="altChunk" or local-name()="object" or local-name()="subDoc"]'):
                        raise DocumentError('Embedded documents are not supported.')
                    for field in root.xpath('//*[local-name()="instrText"]'):
                        if re.search(r'\b(DDE|DDEAUTO|INCLUDETEXT|INCLUDEPICTURE)\b', field.text or '', re.I):
                            raise DocumentError('Remove external document fields before uploading.')
                    for p in root.iter(W + 'p'):
                        # Ignore text nested in a separate textbox paragraph until its own turn.
                        nodes = [n for n in p.iter(W+'t') if next(n.iterancestors(W+'p'), None) is p]
                        if not nodes:
                            continue
                        text = ''.join(n.text or '' for n in nodes)
                        # Hyperlinks, fields, tracked changes, non-text and tabs are view-only.
                        allowed = {W+'p', W+'pPr', W+'r', W+'rPr', W+'t', W+'proofErr',
                                   W+'bookmarkStart', W+'bookmarkEnd'}
                        risky = any(c.tag not in allowed for c in p if isinstance(c.tag,str))
                        for r in p.findall(W+'r'):
                            risky |= any(c.tag not in {W+'rPr',W+'t'} for c in r if isinstance(c.tag,str))
                        risky |= any(n.getparent().tag != W+'r' or n.getparent().getparent() is not p for n in nodes)
                        location = 'Body' if part == parts[0] else 'Header / footer'
                        if any(a.tag == W+'tc' for a in p.iterancestors()):
                            location += ' · Table cell'
                        self._add(text, (part, nodes), not risky, _style(p), location)
        except DocumentError:
            raise
        except Exception as exc:
            raise DocumentError('Could not read that DOCX. Open it in Word and save a clean .docx copy.') from exc

    def _read_pdf(self):
        try:
            if not self.raw.startswith(b'%PDF-'):
                raise DocumentError('That file is not a valid PDF.')
            self.pdf = fitz.open(stream=self.raw, filetype='pdf')
            if self.pdf.needs_pass or not 1 <= len(self.pdf) <= 20:
                raise DocumentError('Use an unlocked PDF with 1–20 pages.')
            if self.pdf.xref_length() > 30000:
                raise DocumentError('This PDF contains too many objects.')
            if self.pdf.embfile_count() or self.pdf.is_form_pdf:
                raise DocumentError('Remove PDF attachments or interactive forms first.')
            # Reject active document actions/embedded objects; PDF is never embedded in the app.
            for k in ('OpenAction','AA','AcroForm'):
                if self.pdf.xref_get_key(self.pdf.pdf_catalog(), k)[0] != 'null':
                    raise DocumentError('Remove interactive actions or forms from this PDF first.')
            for obj in range(1,self.pdf.xref_length()):
                keys=self.pdf.xref_get_keys(obj)
                if any(k in keys for k in ('JS','JavaScript','Launch','AA','EmbeddedFiles','RichMediaContent')):
                    raise DocumentError('Remove interactive actions or embedded content from the PDF first.')
                if 'S' in keys and self.pdf.xref_get_key(obj,'S')[1] in ('/JavaScript','/Launch','/SubmitForm','/ImportData','/Rendition','/GoToR'):
                    raise DocumentError('Remove interactive actions from the PDF first.')
            for page in self.pdf:
                first_unit = len(self.units)
                if page.rect.width > 2400 or page.rect.height > 2400:
                    raise DocumentError('PDF page dimensions are too large.')
                if page.first_annot or page.first_widget:
                    raise DocumentError('Remove annotations and forms before tailoring this PDF.')
                for link in page.get_links():
                    if link['kind'] not in (fitz.LINK_GOTO, fitz.LINK_URI) or (link['kind'] == fitz.LINK_URI and not link.get('uri','').lower().startswith(('http://','https://','mailto:'))):
                        raise DocumentError('Remove interactive PDF actions before tailoring.')
                for block in page.get_text('dict', flags=fitz.TEXTFLAGS_DICT & ~fitz.TEXT_PRESERVE_IMAGES)['blocks']:
                    for line in block.get('lines', []):
                        for span in line['spans']:
                            text = span['text']
                            color = f"#{span['color']:06x}"
                            style = {'size': max(7,min(28,span['size'])), 'bold': bool(span['flags'] & 16),
                                     'italic': bool(span['flags'] & 2), 'color': color}
                            # Any horizontal span can be edited in a reflowed export. Only base fonts
                            # or compatible embedded fonts with verified bounds are eligible for in-place replacement.
                            self._add(text, (page.number, span, line['dir']), True, style, f'Page {page.number+1}')
                if len(self.units)==first_unit:
                    raise DocumentError('At least one PDF page has no selectable text. Use a text-based PDF or run OCR first.')
        except DocumentError:
            raise
        except Exception as exc:
            raise DocumentError('Could not read that PDF. Try an unlocked text-based file.') from exc

    def validate_edits(self, edits):
        if not isinstance(edits, dict) or len(edits) > len(self.units):
            raise DocumentError('Invalid edit list.')
        original = {u['id']:u for u in self.units}
        result = {}
        for uid, text in edits.items():
            if uid not in original or not original[uid]['editable'] or not isinstance(text,str):
                raise DocumentError('An edited block is not available in the source document.')
            old = original[uid]['text']
            if len(text) > max(3000, len(old)+600) or any(ord(c)<32 or 0xD800 <= ord(c)<=0xDFFF for c in text):
                raise DocumentError('Keep every edit on one line and within the allowed length.')
            if text != old:
                result[uid] = text
        if sum(len(result.get(u['id'],u['text'])) for u in self.units) > MAX_TEXT + 10000:
            raise DocumentError('Edited document is too long.')
        return result

    def final_text(self, edits):
        return [edits.get(u['id'],u['text']) for u in self.units]

    def _docx_original(self, edits):
        # Rebuild only edited XML parts; other package content remains byte-identical.
        changed = set()
        for uid, new in edits.items():
            part, nodes = self.refs[uid]
            old = ''.join(n.text or '' for n in nodes)
            # Assign unchanged characters to original runs; replaced characters inherit
            # the run at the replacement position, keeping paragraph/table/run formatting.
            owners = [i for i,n in enumerate(nodes) for _ in (n.text or '')]
            out = [''] * len(nodes)
            for kind,a,b,c,d in difflib.SequenceMatcher(None,old,new,autojunk=False).get_opcodes():
                if kind == 'equal':
                    for pos,char in enumerate(new[c:d],a):
                        out[owners[pos]] += char
                elif kind in ('replace','insert'):
                    idx = owners[min(a,len(owners)-1)] if owners else 0
                    out[idx] += new[c:d]
            for node, text in zip(nodes,out):
                node.text = text
                if text.startswith(' ') or text.endswith(' '):
                    node.set(XMLSPACE,'preserve')
            changed.add(part)
        target = io.BytesIO()
        with zipfile.ZipFile(io.BytesIO(self.raw)) as src, zipfile.ZipFile(target,'w',zipfile.ZIP_DEFLATED) as dst:
            for entry in src.infolist():
                content = etree.tostring(self.roots[entry.filename],encoding='UTF-8',xml_declaration=True,standalone=True) if entry.filename in changed else src.read(entry.filename)
                dst.writestr(entry, content)
        return target.getvalue()

    def _pdf_font(self, page, span, new):
        name=BASE_FONTS.get(span['font'])
        size=span['size']
        if name:
            try:
                new.encode('cp1252')
                return name, None, fitz.get_text_length(new,fontname=name,fontsize=size)
            except Exception as exc:
                raise LayoutError('Edited PDF text contains characters not supported by the original standard font.') from exc
        # Reuse a matching embedded TrueType/OpenType font only when every new
        # character is present. Many subset fonts lack the necessary glyphs.
        normalize=lambda value: re.sub(r'(?:regular|book)$','', re.sub(r'^[A-Z]{6}\+', '', value).casefold().replace(' ','').replace('-',''))
        matches=[f for f in page.get_fonts(full=True) if normalize(f[3])==normalize(span['font'])]
        for f in matches:
            try:
                xref=f[0]
                if xref not in self.font_cache:
                    _,ext,_,buffer=self.pdf.extract_font(xref)
                    if ext not in ('ttf','otf') or not buffer or len(buffer)>8*1024*1024:
                        continue
                    if sum(len(b) for b,_ in self.font_cache.values())+len(buffer)>25*1024*1024:
                        continue
                    self.font_cache[xref]=(buffer,fitz.Font(fontbuffer=buffer))
                buffer,font=self.font_cache[xref]
                if any(not font.has_glyph(ord(c),fallback=0) for c in new):
                    continue
                width=font.text_length(new,fontsize=size)
                return f'RLT{xref}',buffer,width
            except Exception:
                continue
        raise LayoutError('The PDF uses a custom or subset font that cannot reliably render the replacement text.')

    def _pdf_original(self, edits):
        if not edits:
            return self.pdf.tobytes(garbage=4, deflate=True)
        placements = []
        for uid,new in edits.items():
            page_num, span, direction = self.refs[uid]
            page = self.pdf[page_num]
            box = fitz.Rect(span['bbox'])
            if abs(direction[0]-1)>0.01 or abs(direction[1])>0.01 or page.rotation:
                raise LayoutError('Some edited PDF text is rotated and cannot be safely replaced.')
            font,buffer,width = self._pdf_font(page,span,new)
            new_box = fitz.Rect(box.x0,box.y0,max(box.x1,span['origin'][0]+width),box.y1)
            if new_box.x1 > page.rect.x1-4:
                raise LayoutError('A replacement is too long for the available PDF page area.')
            # Avoid redacting or drawing over another original text span.
            for other_id, (p,other,_) in self.refs.items():
                if other_id == uid or p != page_num:
                    continue
                overlap = new_box & fitz.Rect(other['bbox'])
                if not overlap.is_empty and overlap.width > 0.4 and overlap.height > 0.4:
                    raise LayoutError('A replacement may overlap nearby text. Shorten the edit or allow a reformatted copy.')
            for p,_,_,_,_,occupied in placements:
                if p == page_num and not (new_box & occupied).is_empty:
                    raise LayoutError('Two replacements could overlap.')
            placements.append((page_num, span, new, font, buffer, new_box))
        # Remove only original text, keeping background artwork and images.
        for page_num,span,new,font,buffer,_ in placements:
            b=fitz.Rect(span['bbox'])
            inset=fitz.Rect(b.x0+0.04,b.y0+0.04,b.x1-0.04,b.y1-0.04)
            self.pdf[page_num].add_redact_annot(inset, fill=False, cross_out=False)
        for page_num in {x[0] for x in placements}:
            self.pdf[page_num].apply_redactions(images=0,graphics=0,text=0)
        for page_num,span,new,font,buffer,_ in placements:
            rgb = tuple(((span['color'] >> shift)&255)/255 for shift in (16,8,0))
            if buffer:
                self.pdf[page_num].insert_font(fontname=font,fontbuffer=buffer)
            self.pdf[page_num].insert_text(span['origin'],new,fontname=font,fontsize=span['size'],color=rgb)
        data=self.pdf.tobytes(garbage=4,deflate=True)
        # Check that all requested text remains extractable and unrelated text is not lost.
        with fitz.open(stream=data,filetype='pdf') as check:
            for page_num in {x[0] for x in placements}:
                actual = ' '.join(check[page_num].get_text().split())
                expected = [edits.get(u['id'],u['text']) for u in self.units if self.refs[u['id']][0]==page_num]
                expected_counts = Counter(word for line in expected for word in line.split())
                actual_counts = Counter(actual.split())
                if any(actual_counts[word]<n for word,n in expected_counts.items()):
                    raise LayoutError('The PDF text verification failed. Use a reformatted copy or DOCX instead.')
        return data

    def _reflow_docx(self, edits):
        output=io.BytesIO()
        doc=Document()
        for u in self.units:
            p=doc.add_paragraph()
            p.paragraph_format.space_after=Pt(3)
            r=p.add_run(edits.get(u['id'],u['text']))
            r.bold=u['style']['bold']; r.italic=u['style']['italic']
            r.font.size=Pt(u['style']['size'])
            r.font.color.rgb=RGBColor.from_string(u['style']['color'].lstrip('#').upper())
        doc.save(output)
        return output.getvalue()

    def _reflow_pdf(self, edits):
        # PyMuPDF Story provides Unicode-capable PDF text rendering (not rasterization).
        from html import escape as esc
        html=''.join(f'<p style="font-size:{u["style"]["size"]}pt;color:{u["style"]["color"]};font-weight:{"bold" if u["style"]["bold"] else "normal"};font-style:{"italic" if u["style"]["italic"] else "normal"};margin:0 0 4pt 0;overflow-wrap:break-word;">{esc(edits.get(u["id"],u["text"]))}</p>' for u in self.units)
        buf=io.BytesIO()
        writer=fitz.DocumentWriter(buf)
        story=fitz.Story(html=html)
        rect=fitz.paper_rect('a4')
        content=rect + (42,42,-42,-42)
        more=1
        for _ in range(100):
            device=writer.begin_page(rect)
            more,_=story.place(content)
            story.draw(device)
            writer.end_page()
            if not more:
                break
        writer.close()
        if more:
            raise DocumentError('Reformatted PDF exceeds the page limit. Shorten your resume.')
        return buf.getvalue()

    def export(self, fmt, edits, allow_reflow=False):
        edits=self.validate_edits(edits)
        if fmt not in ('pdf','docx'):
            raise DocumentError('Choose PDF or DOCX.')
        if fmt == self.kind == 'docx':
            return self._docx_original(edits), 'original'
        if fmt == self.kind == 'pdf':
            try:
                return self._pdf_original(edits), 'original'
            except LayoutError:
                if not allow_reflow:
                    raise
            except Exception as exc:
                if not allow_reflow:
                    raise LayoutError('The PDF could not be safely edited in place. Allow a reformatted copy or choose DOCX.') from exc
        elif not allow_reflow:
            raise LayoutError('Cross-format conversion reconstructs the text and may change spacing, tables and layout. Enable reformatted export to continue.')
        return (self._reflow_docx(edits) if fmt=='docx' else self._reflow_pdf(edits)), 'reformatted'
