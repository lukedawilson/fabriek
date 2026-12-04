class CdsTextInput extends HTMLElement {
  constructor() {
    super();
    this._internals = this.attachInternals ? this.attachInternals() : null;
    this.attachShadow({mode: "open"});
  }
  connectedCallback() {
    if (this._ready) { return; }
    this._ready = true;
    var root = this.shadowRoot;
    root.innerHTML = '<style>label{display:block;font-size:.75rem;margin-bottom:.25rem}input{box-sizing:border-box;width:100%;padding:.5rem;border:1px solid #8d8d8d;border-radius:2px;background:transparent;color:inherit;font:inherit}</style><label part="label" for="fabriek-text-input"></label><input part="input" id="fabriek-text-input">';
    this._label = root.querySelector("label");
    this._input = root.querySelector("input");
    this._input.type = this.getAttribute("type") || "text";
    this._input.required = this.hasAttribute("required");
    this._input.placeholder = this.getAttribute("placeholder") || "";
    this._label.textContent = this.getAttribute("label") || "";
    this._input.value = this.getAttribute("value") || "";
    if (this._internals) { this._internals.setFormValue(this._input.value); }
    var self = this;
    this._input.addEventListener("input", function () {
      if (self._internals) { self._internals.setFormValue(self._input.value); }
      self.dispatchEvent(new Event("input", {bubbles: true, composed: true}));
    });
  }
  get value() {
    if (this._input) { return this._input.value; }
    return this.getAttribute("value") || "";
  }
  set value(next) {
    if (this._input) { this._input.value = next; }
    else { this.setAttribute("value", next); }
    if (this._internals) { this._internals.setFormValue(this.value); }
  }
}
CdsTextInput.formAssociated = true;
if (!customElements.get("cds-text-input")) {
  customElements.define("cds-text-input", CdsTextInput);
}
