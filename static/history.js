document.querySelectorAll('.delete-form').forEach(form => {
  form.addEventListener('submit', event => {
    if (!window.confirm('Permanently delete this saved analysis? This cannot be undone.')) {
      event.preventDefault();
    }
  });
});
