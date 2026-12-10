// Two conveniences for the report form: a preview of the chosen photo, and a
// submit button that cannot be pressed twice while the upload runs.
(function () {
  const form = document.querySelector(".report-form");
  const input = document.getElementById("photo");
  const preview = document.getElementById("photo-preview");
  const submit = document.getElementById("report-submit");
  if (!form || !input) return;

  input.addEventListener("change", function () {
    const file = input.files && input.files[0];
    if (!preview) return;
    if (!file) {
      preview.hidden = true;
      preview.removeAttribute("src");
      return;
    }
    if (preview.src) URL.revokeObjectURL(preview.src);
    preview.src = URL.createObjectURL(file);
    preview.hidden = false;
  });

  form.addEventListener("submit", function () {
    if (!submit) return;
    submit.disabled = true;
    submit.textContent = "Uploading…";
  });
})();
