/* Optional progressive enhancement; forms still work without JavaScript. */
(() => {
  'use strict';
  const config = document.getElementById('roadmap-config');
  if (config) {
    const choices = Array.from(config.querySelectorAll('input[name="skills"]'));
    const count = document.getElementById('selection-count');
    const clear = document.getElementById('clear-skills');
    const button = document.getElementById('generate-roadmap');
    function updateSelection() {
      const selected = choices.filter(input => input.checked).length;
      count.textContent = selected + ' selected';
      button.disabled = selected === 0;
    }
    choices.forEach(input => input.addEventListener('change', updateSelection));
    clear.hidden = false;
    clear.addEventListener('click', () => {
      choices.forEach(input => { input.checked = false; });
      updateSelection();
    });
    updateSelection();
  }

  document.querySelectorAll('.roadmap-delete').forEach(form => {
    form.addEventListener('submit', event => {
      if (!window.confirm('Delete this saved roadmap and its progress?')) event.preventDefault();
    });
  });

  const form = document.getElementById('progress-form');
  if (!form) return;
  const boxes = Array.from(form.querySelectorAll('input[name="completed"]'));
  const progress = document.getElementById('roadmap-progress');
  const percent = document.getElementById('progress-percent');
  const count = document.getElementById('progress-count');
  const status = document.getElementById('save-status');
  const saved = form.dataset.saved === 'yes';
  let saving = false;
  let dirty = false;

  function update() {
    let done = 0;
    for (const box of boxes) {
      if (box.checked) done++;
      box.closest('.milestone').classList.toggle('complete', box.checked);
    }
    progress.value = done;
    percent.textContent = (boxes.length ? Math.round(100 * done / boxes.length) : 0) + '%';
    count.textContent = done + ' of ' + boxes.length + ' milestones complete';
  }

  async function save() {
    if (!saved) return;
    dirty = true;
    if (saving) return;
    saving = true;
    status.textContent = 'Saving progress…';
    try {
      while (dirty) {
        dirty = false;
        const response = await fetch(form.action, {
          method: 'POST', body: new FormData(form), credentials: 'same-origin',
          headers: { 'Accept': 'application/json' },
        });
        if (!response.ok || response.redirected ||
            !response.headers.get('content-type')?.includes('application/json')) {
          throw new Error('Save failed');
        }
        await response.json();
      }
      status.textContent = 'Progress saved.';
    } catch (_) {
      dirty = true;
      status.textContent = 'Progress is not saved. Select Save progress to retry.';
    } finally {
      saving = false;
    }
  }
  boxes.forEach(box => box.addEventListener('change', () => {
    update();
    if (saved) save();
  }));
  if (saved) {
    form.addEventListener('submit', event => {
      event.preventDefault();
      save();
    });
  } else {
    form.addEventListener('submit', event => event.preventDefault());
  }
  update();
})();
