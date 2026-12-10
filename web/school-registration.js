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

    const empty = document.createElement("p");
    empty.className = "registration-picker-empty";
    empty.textContent = "No matching options.";
    empty.hidden = true;
    menu.append(empty);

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
      menu.insertBefore(group, empty);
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
        search.focus();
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
    const direct = new Set(["PostgreSQL", "MySQL", "MariaDB", "Microsoft SQL Server", "Oracle Database"]);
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

  form.addEventListener("submit", async (event) => {
    event.preventDefault();

    if (!form.reportValidity()) return;

    const email = emailInput.value.trim();
    if (!/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(email)) {
      showStatus("Enter a valid contact email.", "error");
      emailInput.focus();
      return;
    }

    const payload = {};
    new FormData(form).forEach((value, key) => {
      if (key !== "authorized") payload[key] = String(value).trim();
    });
    payload.authorized = document.getElementById("authorized").checked;

    try {
      payload.website = normalizeWebsite(websiteInput.value);
    } catch (error) {
      showStatus(error.message, "error");
      websiteInput.focus();
      return;
    }

    submit.disabled = true;
    submit.setAttribute("aria-busy", "true");
    submit.textContent = "Submitting…";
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

      form.reset();
      const requestMessage = data.database_integration_request
        ? " Database integration request #" + data.database_integration_request.request_id + " was created. Its preliminary assessment is ready for manual technical review."
        : "";
      showStatus(
        (data.message || "Your school inquiry has been submitted.") + requestMessage,
        "success",
      );
      submit.textContent = "Submitted";
    } catch (error) {
      showStatus(
        error.message || "We couldn't submit the form. Please try again.",
        "error",
      );
      submit.disabled = false;
      submit.textContent = "Submit school registration";
    } finally {
      submit.setAttribute("aria-busy", "false");
    }
  });
})();
