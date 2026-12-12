(() => {
  "use strict";

  const form = document.getElementById("school-form");
  if (!form) return;

  const status = document.getElementById("status");
  const submit = document.getElementById("submit");
  const emailInput = document.getElementById("contact_email");
  const schoolTypeInput = document.getElementById("school_type");
  const schoolTypeOtherField = document.getElementById("institution-type-other");
  const schoolTypeOtherInput = document.getElementById("school_type_other");
  const websiteInput = document.getElementById("website");
  const databaseInput = document.getElementById("database_type");
  const requestFields = document.getElementById("database-request-fields");
  const customDatabaseField = document.getElementById("custom-database-field");
  const customDatabaseInput = document.getElementById("custom_database_name");
  const phoneLocalInput = document.getElementById("contact_phone_local");
  const phoneValueInput = document.getElementById("contact_phone");
  const phoneCountryTrigger = document.getElementById("phone-country-trigger");
  const phoneCountryMenu = document.getElementById("phone-country-menu");
  const phoneCountrySearch = document.getElementById("phone-country-search");
  const phoneCountryOptions = document.getElementById("phone-country-options");
  const phoneCountryEmpty = document.getElementById("phone-country-empty");
  const phoneCountryFlag = document.getElementById("phone-country-flag");
  const phoneCountryCode = document.getElementById("phone-country-code");

  // Country calling codes are bundled locally; no IP lookup, GPS, or third-party request.
  const phoneCountries = [
    ["PH","Philippines","63"],["US","United States","1"],["CA","Canada","1"],["GB","United Kingdom","44"],["AU","Australia","61"],["NZ","New Zealand","64"],
    ["SG","Singapore","65"],["MY","Malaysia","60"],["ID","Indonesia","62"],["TH","Thailand","66"],["VN","Vietnam","84"],["KH","Cambodia","855"],["LA","Laos","856"],["MM","Myanmar","95"],["BN","Brunei","673"],["TL","Timor-Leste","670"],
    ["JP","Japan","81"],["KR","South Korea","82"],["CN","China","86"],["HK","Hong Kong","852"],["MO","Macao","853"],["TW","Taiwan","886"],["IN","India","91"],["PK","Pakistan","92"],["BD","Bangladesh","880"],["LK","Sri Lanka","94"],["NP","Nepal","977"],["MV","Maldives","960"],
    ["AE","United Arab Emirates","971"],["SA","Saudi Arabia","966"],["QA","Qatar","974"],["KW","Kuwait","965"],["BH","Bahrain","973"],["OM","Oman","968"],["IL","Israel","972"],["TR","Türkiye","90"],["JO","Jordan","962"],["LB","Lebanon","961"],["IQ","Iraq","964"],["IR","Iran","98"],
    ["FR","France","33"],["DE","Germany","49"],["IT","Italy","39"],["ES","Spain","34"],["PT","Portugal","351"],["NL","Netherlands","31"],["BE","Belgium","32"],["CH","Switzerland","41"],["AT","Austria","43"],["IE","Ireland","353"],["SE","Sweden","46"],["NO","Norway","47"],["DK","Denmark","45"],["FI","Finland","358"],["IS","Iceland","354"],["PL","Poland","48"],["CZ","Czechia","420"],["SK","Slovakia","421"],["HU","Hungary","36"],["RO","Romania","40"],["BG","Bulgaria","359"],["GR","Greece","30"],["UA","Ukraine","380"],["RU","Russia","7"],["HR","Croatia","385"],["SI","Slovenia","386"],["RS","Serbia","381"],["BA","Bosnia and Herzegovina","387"],["ME","Montenegro","382"],["AL","Albania","355"],["MK","North Macedonia","389"],["EE","Estonia","372"],["LV","Latvia","371"],["LT","Lithuania","370"],["LU","Luxembourg","352"],["MT","Malta","356"],["CY","Cyprus","357"],
    ["BR","Brazil","55"],["MX","Mexico","52"],["AR","Argentina","54"],["CL","Chile","56"],["CO","Colombia","57"],["PE","Peru","51"],["VE","Venezuela","58"],["EC","Ecuador","593"],["BO","Bolivia","591"],["UY","Uruguay","598"],["PY","Paraguay","595"],["CR","Costa Rica","506"],["PA","Panama","507"],["GT","Guatemala","502"],["DO","Dominican Republic","1"],["JM","Jamaica","1"],["TT","Trinidad and Tobago","1"],
    ["ZA","South Africa","27"],["NG","Nigeria","234"],["KE","Kenya","254"],["GH","Ghana","233"],["EG","Egypt","20"],["MA","Morocco","212"],["DZ","Algeria","213"],["TN","Tunisia","216"],["ET","Ethiopia","251"],["TZ","Tanzania","255"],["UG","Uganda","256"],["RW","Rwanda","250"],["SN","Senegal","221"],["CI","Côte d’Ivoire","225"],["CM","Cameroon","237"],["ZM","Zambia","260"],["ZW","Zimbabwe","263"],["BW","Botswana","267"],["NA","Namibia","264"],["MU","Mauritius","230"],["MG","Madagascar","261"],
    ["AF","Afghanistan","93"],["AM","Armenia","374"],["AZ","Azerbaijan","994"],["GE","Georgia","995"],["KZ","Kazakhstan","7"],["UZ","Uzbekistan","998"],["KG","Kyrgyzstan","996"],["TJ","Tajikistan","992"],["TM","Turkmenistan","993"],["MN","Mongolia","976"],["FJ","Fiji","679"],["PG","Papua New Guinea","675"],["WS","Samoa","685"],["TO","Tonga","676"],["VU","Vanuatu","678"],["SB","Solomon Islands","677"]
  ];
  const flagForRegion = (region) => region && /^[A-Z]{2}$/.test(region)
    ? String.fromCodePoint(...[...region].map((letter) => 127397 + letter.charCodeAt(0)))
    : "🌐";
  let selectedPhoneCountry = phoneCountries.find(([region]) => region === "PH");

  function detectPhoneCountry() {
    // Ethiconsortia is primarily for Philippine schools: always default to +63.
    // Users can still choose any other country from the searchable country picker.
    return phoneCountries.find(([region]) => region === "PH") || selectedPhoneCountry;
  }

  function syncPhoneValue() {
    const entered = phoneLocalInput.value.trim();
    const digits = entered.replace(/\D/g, "");
    const international = entered.startsWith("+");
    const nationalDigits = digits.replace(/^0+/, "");
    phoneValueInput.value = digits
      ? international ? "+" + digits : "+" + selectedPhoneCountry[2] + nationalDigits
      : "";
  }

  function renderPhoneCountries(query = "") {
    const normalized = query.trim().toLocaleLowerCase();
    phoneCountryOptions.replaceChildren();
    const matches = phoneCountries.filter(([region, name, dial]) =>
      !normalized || name.toLocaleLowerCase().includes(normalized) ||
      region.toLocaleLowerCase().includes(normalized) || ("+" + dial).includes(normalized)
    );
    matches.sort((a, b) => a[1].localeCompare(b[1]));
    matches.forEach(([region, name, dial]) => {
      const option = document.createElement("button");
      option.type = "button";
      option.className = "phone-country-option";
      option.setAttribute("role", "option");
      option.setAttribute("aria-selected", String(region === selectedPhoneCountry[0]));
      const label = document.createElement("span");
      label.textContent = flagForRegion(region) + "  " + name;
      const code = document.createElement("span");
      code.className = "phone-country-option-code";
      code.textContent = "+" + dial;
      option.append(label, code);
      option.addEventListener("click", () => {
        selectedPhoneCountry = [region, name, dial];
        phoneCountryFlag.textContent = flagForRegion(region);
        phoneCountryCode.textContent = "+" + dial;
        phoneCountryMenu.hidden = true;
        phoneCountryTrigger.setAttribute("aria-expanded", "false");
        phoneCountryTrigger.focus();
        syncPhoneValue();
      });
      phoneCountryOptions.append(option);
    });
    phoneCountryEmpty.hidden = matches.length !== 0;
  }

  function closePhoneCountryMenu() {
    phoneCountryMenu.hidden = true;
    phoneCountryTrigger.setAttribute("aria-expanded", "false");
  }

  if (phoneLocalInput && phoneValueInput && phoneCountryTrigger) {
    selectedPhoneCountry = detectPhoneCountry();
    phoneCountryFlag.textContent = flagForRegion(selectedPhoneCountry[0]);
    phoneCountryCode.textContent = "+" + selectedPhoneCountry[2];
    renderPhoneCountries();
    phoneCountryTrigger.addEventListener("click", () => {
      const opening = phoneCountryMenu.hidden;
      phoneCountryMenu.hidden = !opening;
      phoneCountryTrigger.setAttribute("aria-expanded", String(opening));
      if (opening) {
        phoneCountrySearch.value = "";
        renderPhoneCountries();

      }
    });
    phoneCountrySearch.addEventListener("input", () => renderPhoneCountries(phoneCountrySearch.value));
    phoneCountrySearch.addEventListener("keydown", (event) => {
      if (event.key === "Escape") {
        closePhoneCountryMenu();
        phoneCountryTrigger.focus();
      }
    });
    document.addEventListener("pointerdown", (event) => {
      if (!document.getElementById("phone-control").contains(event.target)) closePhoneCountryMenu();
    });
    phoneLocalInput.addEventListener("input", syncPhoneValue);
    phoneLocalInput.addEventListener("change", syncPhoneValue);
    syncPhoneValue();
  }


  // Use the same searchable, grouped picker language as School Integration Setup.
  // Registration remains an intake form: connector-needed engines stay selectable.
  const directDatabaseEngines = new Set([
    "PostgreSQL", "MySQL", "MariaDB", "Microsoft SQL Server", "Oracle Database",
  ]);
  const registrationPickers = new Map();

  function enhanceSelect(select) {
    if (!select || select.dataset.enhanced === "true") return;
    const picker = document.createElement("div");
    picker.className = "registration-picker";
    const trigger = document.createElement("button");
    trigger.type = "button";
    trigger.className = "registration-picker-trigger";
    trigger.setAttribute("aria-haspopup", "listbox");
    trigger.setAttribute("aria-expanded", "false");
    trigger.setAttribute("aria-controls", select.id + "-options");
    trigger.setAttribute("aria-required", String(select.required));
    const triggerLabel = document.createElement("span");
    triggerLabel.className = "registration-picker-value";
    const chevron = document.createElement("span");
    chevron.className = "registration-picker-chevron";
    chevron.setAttribute("aria-hidden", "true");
    trigger.append(triggerLabel, chevron);

    const menu = document.createElement("div");
    menu.className = "registration-picker-menu";
    menu.id = select.id + "-options";
    menu.setAttribute("role", "listbox");
    menu.setAttribute("aria-label", select.labels?.[0]?.textContent?.trim() || "Options");
    menu.hidden = true;

    const searchWrap = document.createElement("div");
    searchWrap.className = "registration-picker-search-wrap";
    const search = document.createElement("input");
    search.type = "search";
    search.className = "registration-picker-search";
    search.placeholder = "Search options";
    search.setAttribute("aria-label", "Search options");
    search.autocomplete = "off";
    search.spellcheck = false;
    searchWrap.append(search);
    menu.append(searchWrap);

    const optionsList = document.createElement("div");
    optionsList.className = "registration-picker-options-list";
    const empty = document.createElement("p");
    empty.className = "registration-picker-empty";
    empty.textContent = "No matching options.";
    empty.hidden = true;
    optionsList.append(empty);
    menu.append(optionsList);

    const optionButtons = [];
    let activeIndex = -1;

    function close() {
      menu.hidden = true;
      trigger.setAttribute("aria-expanded", "false");
      activeIndex = -1;
    }

    function visibleOptions() {
      return optionButtons.filter((button) => !button.hidden && !button.disabled);
    }

    function sync() {
      const selected = select.selectedOptions[0];
      triggerLabel.textContent = selected?.textContent?.trim() || "Choose an option";
      trigger.classList.toggle("has-value", Boolean(select.value));
      optionButtons.forEach((button) => {
        const chosen = button.dataset.value === select.value;
        button.setAttribute("aria-selected", String(chosen));
      });
    }

    function choose(optionButton) {
      if (!optionButton || optionButton.disabled) return;
      select.value = optionButton.dataset.value;
      select.dispatchEvent(new Event("change", { bubbles: true }));
      sync();
      close();
      trigger.focus();
    }

    function filterOptions() {
      const query = search.value.trim().toLocaleLowerCase();
      let visibleCount = 0;
      menu.querySelectorAll(".registration-picker-group").forEach((group) => {
        let groupCount = 0;
        group.querySelectorAll(".registration-picker-option").forEach((button) => {
          const text = button.dataset.searchText || "";
          button.hidden = Boolean(query) && !text.includes(query);
          if (!button.hidden) groupCount += 1;
        });
        group.hidden = groupCount === 0;
        visibleCount += groupCount;
      });
      empty.hidden = visibleCount !== 0;
      activeIndex = -1;
    }

    function addGroup(label, options) {
      if (!options.length) return;
      const group = document.createElement("div");
      group.className = "registration-picker-group";
      const heading = document.createElement("div");
      heading.className = "registration-picker-group-label";
      heading.textContent = label;
      group.append(heading);

      options.forEach((option) => {
        const button = document.createElement("button");
        button.type = "button";
        button.className = "registration-picker-option";
        button.setAttribute("role", "option");
        button.dataset.value = option.value;
        button.dataset.searchText = option.textContent.trim().toLocaleLowerCase();
        button.setAttribute("aria-selected", "false");
        button.disabled = option.disabled;

        const name = document.createElement("span");
        name.className = "registration-picker-option-name";
        name.textContent = option.textContent.trim();
        button.append(name);

        if (select.id === "database_type" && option.value) {
          const ready = directDatabaseEngines.has(option.value);
          if (option.value !== "Not sure yet" && option.value !== "Other / not listed") {
            const statusPill = document.createElement("span");
            statusPill.className = "registration-picker-status" + (ready ? " ready" : "");
            statusPill.textContent = ready ? "Ready" : "Connector needed";
            button.append(statusPill);
            button.dataset.searchText += ready ? " ready" : " connector needed";
          }
        }

        button.addEventListener("click", () => choose(button));
        group.append(button);
        optionButtons.push(button);
      });
      optionsList.insertBefore(group, empty);
    }

    const groups = [];
    let looseOptions = [];
    [...select.children].forEach((child) => {
      if (child.tagName === "OPTGROUP") {
        if (looseOptions.length) {
          groups.push({ label: "Other", options: looseOptions });
          looseOptions = [];
        }
        groups.push({
          label: child.label || "Options",
          options: [...child.children].filter((option) => option.value !== ""),
        });
      } else if (child.tagName === "OPTION" && child.value !== "") {
        looseOptions.push(child);
      }
    });
    if (looseOptions.length) groups.push({ label: groups.length ? "Other" : "Options", options: looseOptions });
    groups.forEach((group) => addGroup(group.label, group.options));

    trigger.addEventListener("click", () => {
      const opening = menu.hidden;
      menu.hidden = !opening;
      trigger.setAttribute("aria-expanded", String(opening));
      if (opening) {
        search.value = "";
        filterOptions();

      }
    });

    search.addEventListener("input", filterOptions);
    search.addEventListener("keydown", (event) => {
      const options = visibleOptions();
      if (event.key === "ArrowDown" && options.length) {
        event.preventDefault();
        activeIndex = 0;
        options[0].focus();
      } else if (event.key === "Escape") {
        event.preventDefault();
        close();
        trigger.focus();
      }
    });

    menu.addEventListener("keydown", (event) => {
      const options = visibleOptions();
      if (!options.length) return;
      if (event.key === "Escape") {
        event.preventDefault();
        close();
        trigger.focus();
      } else if (event.key === "ArrowDown" || event.key === "ArrowUp") {
        event.preventDefault();
        activeIndex = (activeIndex + (event.key === "ArrowDown" ? 1 : -1) + options.length) % options.length;
        options[activeIndex].focus();
      } else if (event.key === "Home" || event.key === "End") {
        event.preventDefault();
        activeIndex = event.key === "Home" ? 0 : options.length - 1;
        options[activeIndex].focus();
      }
    });

    menu.addEventListener("focusin", (event) => {
      if (event.target.classList.contains("registration-picker-option")) {
        activeIndex = visibleOptions().indexOf(event.target);
      }
    });

    document.addEventListener("pointerdown", (event) => {
      if (!picker.contains(event.target)) close();
    });

    select.dataset.enhanced = "true";
    select.classList.add("registration-native-select");
    select.tabIndex = -1;
    select.setAttribute("aria-hidden", "true");
    select.insertAdjacentElement("afterend", picker);
    picker.append(trigger, menu);
    select.addEventListener("change", sync);
    registrationPickers.set(select, { trigger, sync, close });
    sync();
  }

  document.querySelectorAll("#school-form select").forEach(enhanceSelect);

  function updateInstitutionTypeOther() {
    const isOther = schoolTypeInput.value === "Other";
    schoolTypeOtherField.hidden = !isOther;
    schoolTypeOtherInput.required = isOther;
    if (!isOther) schoolTypeOtherInput.value = "";
  }

  schoolTypeInput.addEventListener("change", updateInstitutionTypeOther);
  updateInstitutionTypeOther();

  form.addEventListener("reset", () => {
    requestAnimationFrame(() => {
      registrationPickers.forEach((picker) => {
        picker.close();
        picker.sync();
      });
      updateInstitutionTypeOther();
    });
  });

  form.addEventListener("invalid", (event) => {
    const picker = registrationPickers.get(event.target);
    if (picker) {
      event.preventDefault();
      picker.trigger.focus();
      showStatus("Choose an option from the highlighted dropdown.", "error");
    }
  }, true);


  function updateDatabaseRequestFields() {
    const direct = new Set(["PostgreSQL", "MySQL", "MariaDB", "Microsoft SQL Server", "Oracle Database", "REST / JSON API"]);
    const selected = databaseInput.value;
    const needsRequest = Boolean(selected) && selected !== "Not sure yet" && !direct.has(selected);
    requestFields.hidden = !needsRequest;
    const isCustom = selected === "Other / not listed";
    customDatabaseField.hidden = !isCustom;
    customDatabaseInput.required = isCustom;
  }

  databaseInput.addEventListener("change", updateDatabaseRequestFields);
  updateDatabaseRequestFields();

  function showStatus(message, state) {
    status.textContent = message;
    status.dataset.state = state || "";
  }

  let touchedFields = new WeakSet();
  const fieldErrorNodes = new WeakMap();

  function fieldControl(field) {
    return field.querySelector("select, input:not([type='hidden']), textarea");
  }

  function fieldErrorNode(field, control) {
    let node = fieldErrorNodes.get(field);
    if (node) return node;

    node = document.createElement("p");
    node.className = "field-error";
    node.id = (control.id || "registration-field") + "-error";
    node.hidden = true;
    node.setAttribute("aria-live", "polite");

    const picker = field.querySelector(".registration-picker");
    const phoneControl = field.querySelector(".phone-control");
    (picker || phoneControl || control).insertAdjacentElement("afterend", node);

    const describedBy = (control.getAttribute("aria-describedby") || "").trim();
    control.setAttribute("aria-describedby", [describedBy, node.id].filter(Boolean).join(" "));
    fieldErrorNodes.set(field, node);
    return node;
  }

  function setFieldError(field, control, message) {
    const node = fieldErrorNode(field, control);
    node.textContent = message || "";
    node.hidden = !message;
    control.setAttribute("aria-invalid", String(Boolean(message)));

    const picker = registrationPickers.get(control);
    if (picker) {
      picker.trigger.setAttribute("aria-invalid", String(Boolean(message)));
      picker.trigger.setAttribute("aria-describedby", node.id);
      picker.trigger.classList.toggle("has-error", Boolean(message));
    }
    return !message;
  }

  function validateField(field) {
    const control = fieldControl(field);
    if (!control || field.closest("[hidden]") || control.disabled) return true;

    const value = String(control.value || "").trim();
    const label = field.querySelector("label")?.textContent?.replace("Optional", "").trim() || "this field";
    let message = "";

    if (control.required && control.type === "checkbox" && !control.checked) {
      message = "Please confirm this authorization before continuing.";
    } else if (control.required && !value) {
      message = control.tagName === "SELECT" ? "Please choose an option." : "Please enter " + label.toLocaleLowerCase() + ".";
    } else if (value && control.type === "email" && !/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(value)) {
      message = "Enter a valid email address, such as name@school.org.";
    } else if (value && control.type === "url" && !control.validity.valid) {
      message = "Enter a valid URL beginning with https://.";
    } else if (value && control.id === "website") {
      try {
        normalizeWebsite(value);
      } catch {
        message = "Enter a valid school website URL.";
      }
    }

    return setFieldError(field, control, message);
  }

  function authorizationErrorNode() {
    const consent = document.getElementById("authorized")?.closest(".consent");
    if (!consent) return null;

    let error = consent.nextElementSibling;
    if (!error?.classList.contains("consent-error")) {
      error = document.createElement("p");
      error.className = "field-error consent-error";
      error.id = "authorized-error";
      error.hidden = true;
      error.setAttribute("aria-live", "polite");
      consent.insertAdjacentElement("afterend", error);
    }
    return error;
  }

  function clearAuthorizationError() {
    const checkbox = document.getElementById("authorized");
    const error = authorizationErrorNode();
    if (error) {
      error.textContent = "";
      error.hidden = true;
    }
    if (checkbox) {
      checkbox.removeAttribute("aria-invalid");
      const describedBy = (checkbox.getAttribute("aria-describedby") || "")
        .split(/\\s+/)
        .filter((id) => id && id !== "authorized-error");
      if (describedBy.length) checkbox.setAttribute("aria-describedby", describedBy.join(" "));
      else checkbox.removeAttribute("aria-describedby");
    }
  }

  function validateAuthorization() {
    const checkbox = document.getElementById("authorized");
    if (!checkbox) return true;

    const error = authorizationErrorNode();
    if (!error) return true;
    checkbox.setAttribute("aria-describedby", error.id);
    const message = checkbox.checked ? "" : "Please confirm that you are authorized to submit this inquiry.";
    error.textContent = message;
    error.hidden = !message;
    checkbox.setAttribute("aria-invalid", String(Boolean(message)));
    return !message;
  }

  function requiredFieldsReady() {
    let ready = true;
    form.querySelectorAll(".field").forEach((field) => {
      const control = fieldControl(field);
      if (!control || control.disabled) return;
      const hiddenAncestor = field.closest("[hidden]");
      if (hiddenAncestor && !hiddenAncestor.classList.contains("form-section")) return;
      const value = String(control.value || "").trim();
      if (control.required && control.type === "checkbox" && !control.checked) ready = false;
      else if (control.required && !value) ready = false;
      else if (value && control.type === "email" && !/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(value)) ready = false;
      else if (value && control.type === "url" && !control.validity.valid) ready = false;
      else if (value && control.id === "website") {
        try { normalizeWebsite(value); } catch { ready = false; }
      }
    });
    const authorization = document.getElementById("authorized");
    if (authorization && !authorization.checked) ready = false;
    return ready;
  }

  function updateSubmitAvailability() {
    if (submit && !submit.classList.contains("is-loading") && !submit.classList.contains("is-success")) {
      submit.disabled = !requiredFieldsReady();
    }
  }

  function validateAllFields() {
    let valid = true;
    form.querySelectorAll(".field").forEach((field) => {
      if (!validateField(field)) valid = false;
    });
    if (!validateAuthorization()) valid = false;

    if (!valid) {
      const firstInvalid = form.querySelector('[aria-invalid="true"]');
      const picker = firstInvalid && registrationPickers.get(firstInvalid);
      (picker?.trigger || firstInvalid)?.focus();
    }
    return valid;
  }

  form.addEventListener("input", () => {
    updateSubmitAvailability();
    updateContinueAvailability();
  });
  form.addEventListener("change", () => {
    updateSubmitAvailability();
    updateContinueAvailability();
  });

  form.addEventListener("focusout", (event) => {
    const field = event.target.closest?.(".field");
    if (!field || !form.contains(field)) return;
    const control = fieldControl(field);
    if (!control) return;
    touchedFields.add(field);
    validateField(field);
  }, true);

  form.addEventListener("change", (event) => {
    if (event.target.id === "authorized") {
      validateAuthorization();
      return;
    }
    const field = event.target.closest?.(".field");
    if (field && touchedFields.has(field)) validateField(field);
  });

  form.addEventListener("reset", () => {
    requestAnimationFrame(() => {
      form.querySelectorAll(".field-error").forEach((node) => {
        node.textContent = "";
        node.hidden = true;
      });
      form.querySelectorAll('[aria-invalid="true"]').forEach((node) => node.removeAttribute("aria-invalid"));
      form.querySelectorAll(".has-error").forEach((node) => node.classList.remove("has-error"));
      touchedFields = new WeakSet();
      updateSubmitAvailability();
    updateContinueAvailability();
    });
  });

  function normalizeWebsite(value) {
    const candidate = value.trim();
    if (!candidate) return "";
    const withProtocol = /^https?:\/\//i.test(candidate)
      ? candidate
      : "https://" + candidate;

    let parsed;
    try {
      parsed = new URL(withProtocol);
    } catch {
      throw new Error("Enter a valid school website URL.");
    }

    if (
      !["http:", "https:"].includes(parsed.protocol) ||
      !parsed.hostname ||
      parsed.username ||
      parsed.password
    ) {
      throw new Error("Enter a valid school website URL.");
    }

    return parsed.toString();
  }


  const formSteps = [...form.querySelectorAll(":scope > .form-section")];
  const consent = form.querySelector(".consent");
  const finePrint = form.querySelector(".fine-print");
  const stepNames = ["Institution", "Contact", "Database"];
  const stepper = document.createElement("div");
  stepper.className = "registration-stepper";
  stepper.setAttribute("aria-label", "Registration progress");
  stepper.innerHTML = '<span class="step-progress-label">Step 1 of 3</span><div class="step-progress-track"><span></span></div><div class="step-progress-name">Institution</div>';
  form.insertBefore(stepper, formSteps[0]);
  const wizardActions = document.createElement("div");
  wizardActions.className = "wizard-actions";
  wizardActions.innerHTML = '<button type="button" class="wizard-back" hidden>Back</button><button type="button" class="wizard-next" disabled aria-disabled="true">Continue</button>';
  submit.insertAdjacentElement("beforebegin", wizardActions);
  let activeStep = 0;
  function showStep(index) {
    activeStep = Math.max(0, Math.min(formSteps.length - 1, index));
    formSteps.forEach((section, i) => { section.hidden = i !== activeStep; });
    if (consent) consent.hidden = activeStep !== formSteps.length - 1;
    if (activeStep !== formSteps.length - 1) clearAuthorizationError();
    submit.hidden = activeStep !== formSteps.length - 1;
    if (finePrint) finePrint.hidden = activeStep !== formSteps.length - 1;
    updateSubmitAvailability();
    wizardActions.querySelector(".wizard-back").hidden = activeStep === 0;
    wizardActions.querySelector(".wizard-next").hidden = activeStep === formSteps.length - 1;
    stepper.querySelector(".step-progress-label").textContent = "Step " + (activeStep + 1) + " of " + formSteps.length;
    stepper.querySelector(".step-progress-name").textContent = stepNames[activeStep];
    updateContinueAvailability();
  }
  function currentStepReady(index) {
    let ready = true;
    formSteps[index].querySelectorAll(".field").forEach((field) => {
      if (field.closest("[hidden]")) return;
      const control = fieldControl(field);
      if (!control || control.disabled) return;
      const value = String(control.value || "").trim();
      if (control.required && control.type === "checkbox" && !control.checked) ready = false;
      else if (control.required && !value) ready = false;
      else if (value && (control.type === "email" || control.type === "url") && !control.validity.valid) ready = false;
      else if (value && control.id === "website") {
        try { normalizeWebsite(value); } catch { ready = false; }
      }
    });
    return ready;
  }

  function updateContinueAvailability() {
    const next = wizardActions.querySelector(".wizard-next");
    const ready = currentStepReady(activeStep);
    if (next) {
      next.disabled = !ready;
      next.setAttribute("aria-disabled", String(!ready));
    }
  }

  // Progress records confirmed navigation, not field-by-field completion.
  function advanceProgress(completedStepCount) {
    const progress = stepper.querySelector(".step-progress-track span");
    if (progress) {
      progress.style.width = (completedStepCount / formSteps.length * 100) + "%";
    }
  }

  function validateStep(index) {
    let valid = true;
    formSteps[index].querySelectorAll(".field").forEach(field => { if (!validateField(field)) valid = false; });
    if (index === formSteps.length - 1 && !validateAuthorization()) valid = false;
    if (!valid) {
      const invalid = formSteps[index].querySelector('[aria-invalid="true"]');
      const picker = invalid && registrationPickers.get(invalid);
      (picker?.trigger || invalid)?.focus();
    }
    return valid;
  }
  wizardActions.querySelector(".wizard-next").addEventListener("click", () => {
    if (validateStep(activeStep)) {
      advanceProgress(activeStep + 1);
      showStep(activeStep + 1);
    }
  });
  wizardActions.querySelector(".wizard-back").addEventListener("click", () => {
    const previousStep = Math.max(0, activeStep - 1);
    advanceProgress(previousStep);
    showStep(previousStep);
  });
  showStep(0);
  updateSubmitAvailability();

  form.addEventListener("submit", async (event) => {
    event.preventDefault();

    if (!validateAllFields()) return;

    const email = emailInput.value.trim();

    const payload = {};
    new FormData(form).forEach((value, key) => {
      if (key !== "authorized" && key !== "contact_phone_local") payload[key] = String(value).trim();
    });
    payload.authorized = document.getElementById("authorized").checked;

    payload.website = websiteInput.value.trim()
      ? normalizeWebsite(websiteInput.value)
      : "";

    submit.disabled = true;
    submit.setAttribute("aria-busy", "true");
    submit.classList.remove("is-success");
    submit.classList.add("is-loading");
    submit.querySelector(".submit-label").textContent = "Submitting…";
    showStatus("", "");

    try {
      const response = await fetch("/api/schools/registrations", {
        method: "POST",
        credentials: "same-origin",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
      });
      const data = await response.json().catch(() => ({}));

      if (!response.ok) {
        const detail = typeof data.detail === "string" ? data.detail : "";
        throw new Error(detail || "We couldn't submit the form. Please review your details and try again.");
      }

      submit.classList.remove("is-loading");
      submit.classList.add("is-success");
      submit.querySelector(".submit-label").textContent = "Submitted";
      form.reset();
      showStep(formSteps.length - 1);
      const requestMessage = data.database_integration_request
        ? " Database integration request #" + data.database_integration_request.request_id + " was created. Its preliminary assessment is ready for manual technical review."
        : "";
      showStatus(
        (data.message || "Your school inquiry has been submitted.") + requestMessage,
        "success",
      );

    } catch (error) {
      showStatus(
        error.message || "We couldn't submit the form. Please try again.",
        "error",
      );
      submit.classList.remove("is-loading", "is-success");
      submit.querySelector(".submit-label").textContent = "Submit registration";
      submit.disabled = false;
    } finally {
      submit.setAttribute("aria-busy", "false");
    }
  });
})();
