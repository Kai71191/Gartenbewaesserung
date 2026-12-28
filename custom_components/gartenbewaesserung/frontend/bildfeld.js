/*
 * Bildfeld für die Einstellungen eines Kreises.
 *
 * Zeigt die Bildauswahl von Home Assistant mit Vorschau, Zoom und Zuschneiden, wie bei
 * Personen und Bereichen. In Formularen von Integrationen fehlt sie, deshalb meldet
 * dieses Modul einen eigenen Feldtyp an.
 */
const TYPE = "ha-selector-gartenbewaesserung_bild";
const UPLOAD = "ha-picture-upload";
const TIMEOUT = 10000;

class GartenbewaesserungBild extends HTMLElement {
  constructor() {
    super();
    this.attachShadow({ mode: "open" });
    this.shadowRoot.innerHTML = `
      <style>
        :host { display: block; }
        label { display: block; margin-bottom: 8px; }
        #hint { margin-top: 8px; color: var(--secondary-text-color); font-size: 12px; }
        [hidden] { display: none; }
      </style>
      <label></label><div id="field"></div><div id="hint"></div>`;
  }

  set hass(hass) {
    this._hass = hass;
    if (this._loader) this._loader.hass = hass;
  }

  set label(text) {
    this.shadowRoot.querySelector("label").textContent = text || "";
  }

  set helper(helper) {
    // Der Hinweis kommt als Text oder als fertige Vorlage, die ihn enthält.
    const text =
      typeof helper === "string"
        ? helper
        : helper?.values?.find((value) => typeof value === "string");
    this.shadowRoot.querySelector("#hint").textContent = text || "";
  }

  set selector(selector) {
    this._config = selector?.gartenbewaesserung_bild || {};
  }

  set value(value) {
    this._value = value || null;
    if (this._upload) this._upload.value = this._value;
  }

  get value() {
    return this._value || undefined;
  }

  connectedCallback() {
    if (this._upload || this._loading) return;
    this._loading = true;
    this._load().finally(() => {
      this._loading = false;
    });
  }

  async _load() {
    const field = this.shadowRoot.querySelector("#field");
    if (!customElements.get(UPLOAD)) {
      // Home Assistant lädt die Bildauswahl erst, wenn ein Medienfeld sie braucht.
      const loader = document.createElement("ha-selector");
      loader.hidden = true;
      loader.hass = this._hass;
      loader.selector = { media: { accept: ["image/*"], image_upload: true } };
      this._loader = loader;
      field.append(loader);
      const late = new Promise((resolve) => setTimeout(resolve, TIMEOUT));
      await Promise.race([customElements.whenDefined(UPLOAD), late]);
      loader.remove();
      this._loader = undefined;
    }
    if (!customElements.get(UPLOAD)) {
      field.textContent =
        "Die Bildauswahl konnte nicht geladen werden. Bitte die Seite neu laden.";
      return;
    }
    const upload = document.createElement(UPLOAD);
    upload.crop = true;
    upload.cropOptions = {
      round: false,
      type: "image/jpeg",
      quality: 0.9,
      aspectRatio: this._config.aspect_ratio,
    };
    upload.original = true;
    upload.value = this._value;
    upload.addEventListener("change", (event) => {
      event.stopPropagation();
      this._value = upload.value || null;
      this.dispatchEvent(
        new CustomEvent("value-changed", {
          detail: { value: this.value },
          bubbles: true,
          composed: true,
        })
      );
    });
    this._upload = upload;
    field.append(upload);
  }
}

if (!customElements.get(TYPE)) customElements.define(TYPE, GartenbewaesserungBild);
