const resumeInput = document.getElementById('resume');
const filename = document.getElementById('filename');
resumeInput.addEventListener('change', () => {
  filename.textContent = resumeInput.files.length
    ? resumeInput.files[0].name
    : 'Text-based PDF · up to 5 MB';
});
