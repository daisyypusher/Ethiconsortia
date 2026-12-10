(() => {
  "use strict";

  const form = document.getElementById("school-form");
  if (!form) return;

  const status = document.getElementById("status");
  const submit = document.getElementById("submit");
  const emailInput = document.getElementById("contact_email");
  const websiteInput = document.getElementById("website");
  const databaseInput = document.getElementById("database_type");
  const requestFields = document.getElementById("database-request-fields");
  const customDatabaseField = document.getElementById("custom-database-field");
  const customDatabaseInput = document.getElementById("custom_database_name");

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
