// One form and one text preview are shared by all four layouts. Changing the
// selected style never replaces a form field or sends user data to the server.
(() => {
  'use strict';

  const builderForm = document.getElementById('builder-form');
  const resumePreview = document.getElementById('resume-preview');
  const templateChoices = document.querySelectorAll('input[name="resume-template"]');
  const activeTemplate = document.getElementById('active-template');
  const placeholder = resumePreview.querySelector('.preview-placeholder');
  const side = resumePreview.querySelector('.resume-side');
  const main = resumePreview.querySelector('.resume-main');
  const printButton = document.getElementById('print-resume');
  const fields = ['name', 'email', 'education', 'skills', 'projects', 'experience'];
  const templates = new Map([
    ['professional', 'Professional'],
    ['modern', 'Modern'],
    ['minimal', 'Minimal'],
    ['ats', 'ATS-friendly']
  ]);

  const previews = new Map(fields.map(field => [
    field, resumePreview.querySelector('[data-preview="' + field + '"]')
  ]));
  const sections = new Map(fields.slice(2).map(field => [
    field, resumePreview.querySelector('[data-section="' + field + '"]')
  ]));

  function updatePreview() {
    const hasContent = new Map();
    for (const field of fields) {
      // textContent (not innerHTML) keeps even pasted markup literal.
      const value = builderForm.elements.namedItem(field).value.trim();
      hasContent.set(field, Boolean(value));
      const preview = previews.get(field);
      preview.textContent = value || (field === 'name' ? 'Your name' : '');
      if (field === 'email') preview.hidden = !value;
      if (sections.has(field)) sections.get(field).hidden = !value;
    }
    side.hidden = !hasContent.get('education') && !hasContent.get('skills');
    main.hidden = !hasContent.get('projects') && !hasContent.get('experience');
    // If only one column has content, let it occupy the full available width.
    resumePreview.classList.toggle('has-both-columns', !side.hidden && !main.hidden);
    placeholder.hidden = !side.hidden || !main.hidden;
  }

  function updateTemplate() {
    const choice = Array.from(templateChoices).find(input => input.checked);
    const key = choice && templates.has(choice.value) ? choice.value : 'professional';
    resumePreview.dataset.template = key;
    activeTemplate.textContent = templates.get(key);
  }

  builderForm.addEventListener('input', updatePreview);
  builderForm.addEventListener('change', updatePreview);
  builderForm.addEventListener('submit', event => event.preventDefault());
  templateChoices.forEach(input => input.addEventListener('change', updateTemplate));

  function syncPage() {
    updateTemplate();
    updatePreview();
  }
  printButton.addEventListener('click', () => {
    syncPage();
    window.print();
  });
  window.addEventListener('beforeprint', syncPage);
  window.addEventListener('pageshow', syncPage);
  syncPage();
})();
