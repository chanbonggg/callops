const dueFields = document.querySelector("#new-due-fields[data-collapsible]");
if (dueFields) {
  const toggle = document.querySelector("#toggle-due");
  dueFields.hidden = true;
  toggle.hidden = false;
  toggle.setAttribute("aria-expanded", "false");
  toggle.addEventListener("click", () => {
    const collapsed = !dueFields.hidden;
    dueFields.hidden = collapsed;
    toggle.setAttribute("aria-expanded", String(!collapsed));
    toggle.textContent = collapsed ? "기한 설정" : "기한 접기";
    if (!collapsed) dueFields.querySelector("input").focus();
  });
}

const clearDue = document.querySelector("[data-clear-due]");
if (clearDue) {
  const fields = document.getElementById(clearDue.dataset.clearDue);
  const inputs = [...fields.querySelectorAll("input")];
  const update = () => { clearDue.hidden = !inputs.some(input => input.value); };
  fields.addEventListener("input", update);
  clearDue.addEventListener("click", () => {
    inputs.forEach(input => { input.value = ""; });
    inputs[0].focus();
    update();
  });
  update();
}
