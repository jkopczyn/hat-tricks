// Three conveniences for the report form: a preview of the chosen photo, a
// check that a hat and a photo were chosen, and a submit button that cannot be
// pressed twice while the upload runs.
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

  form.addEventListener("submit", function (event) {
    const hatChosen = form.querySelector('input[name="hat"]:checked');
    const photoChosen = input.files && input.files.length > 0;
    const problem = !hatChosen ? form.dataset.pickAHat : !photoChosen ? form.dataset.photoRequired : "";
    if (problem) {
      event.preventDefault();
      let shown = document.querySelector(".form-error");
      if (!shown) {
        shown = document.createElement("p");
        shown.className = "error form-error";
        shown.setAttribute("role", "alert");
        form.before(shown);
      }
      shown.textContent = problem;
      return;
    }
    if (!submit) return;
    submit.disabled = true;
    submit.textContent = "Uploading…";
  });
})();
