document.addEventListener("DOMContentLoaded", () => {
  initThemeToggle();
  initFlashMessages();
  initPasswordToggles();
  initDemoAccountChips();
  initLoginValidation();
  initResetValidation();
  initLeaveForm();
  initTableFilters();
  initFacultyStatusFilters();
  initTimetableTools();
  initEventsCalendar();
});

/**
 * Add dismiss buttons to flash messages and auto-hide success/toast alerts.
 */
function initFlashMessages() {
  document.querySelectorAll(".flash").forEach((flash) => {
    const closeBtn = document.createElement("button");
    closeBtn.type = "button";
    closeBtn.className = "flash-close";
    closeBtn.setAttribute("aria-label", "Dismiss message");
    closeBtn.textContent = "×";
    closeBtn.addEventListener("click", () => flash.remove());
    flash.appendChild(closeBtn);

    if (flash.classList.contains("ok") || flash.classList.contains("toast")) {
      setTimeout(() => {
        flash.style.transition = "opacity 0.25s ease";
        flash.style.opacity = "0";
        setTimeout(() => flash.remove(), 260);
      }, 5000);
    }
  });
}

/**
 * Add Show / Hide toggle buttons to password inputs.
 */
function initPasswordToggles() {
  document.querySelectorAll('input[type="password"]').forEach((input) => {
    if (input.parentElement?.classList.contains("pw-wrap")) return;

    const wrap = document.createElement("div");
    wrap.className = "pw-wrap";
    input.parentNode.insertBefore(wrap, input);
    wrap.appendChild(input);

    const toggle = document.createElement("button");
    toggle.type = "button";
    toggle.className = "pw-toggle";
    toggle.textContent = "Show";
    toggle.setAttribute("aria-label", "Toggle password visibility");

    toggle.addEventListener("click", () => {
      const showing = input.type === "text";
      input.type = showing ? "password" : "text";
      toggle.textContent = showing ? "Show" : "Hide";
    });

    wrap.appendChild(toggle);
  });
}

/**
 * Turn demo credentials on the login page into one-click fill chips.
 */
function initDemoAccountChips() {
  const demoBox = document.querySelector(".demo");
  const emailInput = document.querySelector('.auth-form input[name="email"]');
  const passwordInput = document.querySelector('.auth-form input[name="password"]');
  if (!demoBox || !emailInput || !passwordInput) return;

  const matches = [...demoBox.textContent.matchAll(/([\w.+-]+@[\w.-]+\.\w+)\s*\/\s*(\S+)/g)];
  if (!matches.length) return;

  const title = demoBox.querySelector("b");
  demoBox.innerHTML = "";
  if (title) demoBox.appendChild(title);

  matches.forEach(([, email, password]) => {
    const chip = document.createElement("button");
    chip.type = "button";
    chip.className = "demo-chip";
    chip.textContent = `${email} / ${password}`;
    chip.title = "Click to fill login form";
    chip.addEventListener("click", () => {
      emailInput.value = email;
      passwordInput.value = password;
      emailInput.dispatchEvent(new Event("input", { bubbles: true }));
      passwordInput.dispatchEvent(new Event("input", { bubbles: true }));
      emailInput.focus();
    });
    demoBox.appendChild(chip);
  });
}

/**
 * Client-side live and submit validation for the login form.
 */
function initLoginValidation() {
  const form = document.getElementById("login-form");
  if (!form) return;

  const emailInput = form.querySelector('input[name="email"]');
  const passwordInput = form.querySelector('input[name="password"]');
  const submitBtn = form.querySelector('button[type="submit"]');
  const emailErr = form.querySelector('[data-error-for="email"]');
  const passwordErr = form.querySelector('[data-error-for="password"]');
  const emailRegex = /^[^\s@]+@[^\s@]+\.[^\s@]{2,}$/;

  const setFieldState = (input, errEl, message) => {
    if (!input || !errEl) return true;
    errEl.textContent = message;
    input.classList.toggle("is-invalid", Boolean(message));
    input.classList.toggle("is-valid", !message && Boolean(input.value));
    input.setAttribute("aria-invalid", message ? "true" : "false");
    return !message;
  };

  const validateEmail = () => {
    const val = emailInput.value.trim();
    if (!val) return setFieldState(emailInput, emailErr, "Email address is required.");
    if (val.length > 100) return setFieldState(emailInput, emailErr, "Email must be 100 characters or fewer.");
    if (!emailRegex.test(val)) return setFieldState(emailInput, emailErr, "Enter a valid email address (e.g. name@college.com).");
    return setFieldState(emailInput, emailErr, "");
  };

  const validatePassword = () => {
    const val = passwordInput.value;
    if (!val) return setFieldState(passwordInput, passwordErr, "Password is required.");
    if (!val.trim()) return setFieldState(passwordInput, passwordErr, "Password cannot be only spaces.");
    if (val.length < 6) {
      return setFieldState(
        passwordInput,
        passwordErr,
        `Password must be at least 6 characters (${val.length}/6).`
      );
    }
    if (val.length > 128) return setFieldState(passwordInput, passwordErr, "Password must be 128 characters or fewer.");
    return setFieldState(passwordInput, passwordErr, "");
  };

  let emailTouched = Boolean(emailErr?.textContent);
  let passwordTouched = Boolean(passwordErr?.textContent);

  emailInput?.addEventListener("blur", () => {
    emailTouched = true;
    validateEmail();
  });
  emailInput?.addEventListener("input", () => {
    if (emailTouched || emailInput.classList.contains("is-invalid")) validateEmail();
  });

  passwordInput?.addEventListener("blur", () => {
    passwordTouched = true;
    validatePassword();
  });
  passwordInput?.addEventListener("input", () => {
    if (passwordTouched || passwordInput.classList.contains("is-invalid")) validatePassword();
  });

  form.addEventListener("submit", (event) => {
    emailTouched = true;
    passwordTouched = true;
    emailInput.value = emailInput.value.trim();

    const emailOk = validateEmail();
    const passwordOk = validatePassword();

    if (!emailOk || !passwordOk) {
      event.preventDefault();
      (emailOk ? passwordInput : emailInput)?.focus();
      return;
    }

    if (submitBtn) {
      submitBtn.disabled = true;
      submitBtn.textContent = "Logging in...";
    }
  });
}

/**
 * Auto-fill weekday from leave date, validate time range, and show character count.
 */
function initLeaveForm() {
  const dateInput = document.getElementById("leave_date");
  const dayInput = document.getElementById("leave_day");
  const form = document.querySelector(".leave-form");

  const updateDay = () => {
    if (!dateInput || !dayInput) return;
    const d = dateInput.value ? new Date(`${dateInput.value}T00:00:00`) : null;
    dayInput.value = d && !Number.isNaN(d.getTime())
      ? d.toLocaleDateString("en-US", { weekday: "long" })
      : "";
  };

  if (dateInput && dayInput) {
    dateInput.addEventListener("change", updateDay);
    updateDay();
  }

  if (!form) return;

  const fromInput = form.querySelector('input[name="from_time"]');
  const toInput = form.querySelector('input[name="to_time"]');
  const reasonInput = form.querySelector('textarea[name="reason"]');

  const validateTimes = () => {
    if (!fromInput || !toInput) return;
    if (fromInput.value && toInput.value && toInput.value <= fromInput.value) {
      toInput.setCustomValidity("'To time' must be after 'From time'.");
    } else {
      toInput.setCustomValidity("");
    }
  };

  fromInput?.addEventListener("change", validateTimes);
  toInput?.addEventListener("change", validateTimes);
  form.addEventListener("submit", validateTimes);

  if (reasonInput) {
    const max = Number(reasonInput.getAttribute("maxlength")) || 300;
    const hint = document.createElement("span");
    hint.className = "char-hint";
    const refreshCount = () => {
      hint.textContent = `${reasonInput.value.length} / ${max}`;
    };
    reasonInput.insertAdjacentElement("afterend", hint);
    reasonInput.addEventListener("input", refreshCount);
    refreshCount();
  }
}

/**
 * Add a live search box to cards containing tables with multiple rows.
 */
function initTableFilters() {
  document.querySelectorAll(".card").forEach((card) => {
    const table = card.querySelector("table");
    const heading = card.querySelector("h3");
    if (!table || !heading) return;

    const rows = [...table.querySelectorAll("tr")].slice(1);
    if (rows.length < 2) return;

    const toolbar = document.createElement("div");
    toolbar.className = "table-toolbar";
    heading.parentNode.insertBefore(toolbar, heading);
    toolbar.appendChild(heading);

    const search = document.createElement("input");
    search.type = "search";
    search.className = "table-search";
    search.placeholder = "Filter rows...";
    search.setAttribute("aria-label", `Filter ${heading.textContent}`);

    search.addEventListener("input", () => {
      const q = search.value.trim().toLowerCase();
      rows.forEach((row) => {
        const match = !q || row.textContent.toLowerCase().includes(q);
        row.style.display = match ? "" : "none";
      });
    });

    toolbar.appendChild(search);
  });
}

/**
 * Interactive month calendar, date/category filters, and time validation for /events.
 */
function initEventsCalendar() {
  const dataEl = document.getElementById("events-data");
  const grid = document.getElementById("cal-grid");
  const titleEl = document.getElementById("cal-title");
  if (!dataEl || !grid || !titleEl) return;

  let events = [];
  try {
    events = JSON.parse(dataEl.textContent || "[]");
  } catch {
    events = [];
  }

  const eventDates = new Set(events.map((ev) => ev.event_date));
  const now = new Date();
  const todayIso = `${now.getFullYear()}-${String(now.getMonth() + 1).padStart(2, "0")}-${String(now.getDate()).padStart(2, "0")}`;

  let viewYear = now.getFullYear();
  let viewMonth = now.getMonth();
  let selectedDate = null;
  let selectedCategory = "all";

  const prevBtn = document.getElementById("cal-prev");
  const nextBtn = document.getElementById("cal-next");
  const clearBtn = document.getElementById("cal-clear");
  const dateLabel = document.getElementById("selected-date-label");
  const cards = [...document.querySelectorAll("#event-list .event-card")];
  const emptyMsg = document.getElementById("empty-filter");

  const applyFilters = () => {
    let visible = 0;
    cards.forEach((card) => {
      const catMatch = selectedCategory === "all" || card.dataset.category === selectedCategory;
      const dateMatch = !selectedDate || card.dataset.date === selectedDate;
      const show = catMatch && dateMatch;
      card.style.display = show ? "" : "none";
      if (show) visible += 1;
    });

    if (emptyMsg) emptyMsg.hidden = visible > 0;
    if (clearBtn) clearBtn.hidden = !selectedDate;
    if (dateLabel) {
      dateLabel.textContent = selectedDate ? `Showing: ${selectedDate}` : "";
    }
  };

  const renderCalendar = () => {
    const firstDay = new Date(viewYear, viewMonth, 1).getDay();
    const daysInMonth = new Date(viewYear, viewMonth + 1, 0).getDate();
    titleEl.textContent = new Date(viewYear, viewMonth, 1).toLocaleDateString("en-US", {
      month: "long",
      year: "numeric",
    });

    grid.innerHTML = "";
    for (let i = 0; i < firstDay; i += 1) {
      const blank = document.createElement("span");
      blank.className = "cal-day empty";
      grid.appendChild(blank);
    }

    for (let day = 1; day <= daysInMonth; day += 1) {
      const iso = `${viewYear}-${String(viewMonth + 1).padStart(2, "0")}-${String(day).padStart(2, "0")}`;
      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = "cal-day";
      if (iso === todayIso) btn.classList.add("today");
      if (iso === selectedDate) btn.classList.add("selected");
      if (eventDates.has(iso)) btn.classList.add("has-event");

      btn.textContent = String(day);
      if (eventDates.has(iso)) {
        const dot = document.createElement("span");
        dot.className = "dot";
        btn.appendChild(dot);
      }

      btn.addEventListener("click", () => {
        selectedDate = selectedDate === iso ? null : iso;
        renderCalendar();
        applyFilters();
      });

      grid.appendChild(btn);
    }
  };

  prevBtn?.addEventListener("click", () => {
    viewMonth -= 1;
    if (viewMonth < 0) {
      viewMonth = 11;
      viewYear -= 1;
    }
    renderCalendar();
  });

  nextBtn?.addEventListener("click", () => {
    viewMonth += 1;
    if (viewMonth > 11) {
      viewMonth = 0;
      viewYear += 1;
    }
    renderCalendar();
  });

  clearBtn?.addEventListener("click", () => {
    selectedDate = null;
    renderCalendar();
    applyFilters();
  });

  document.querySelectorAll("#category-filters .pill").forEach((pill) => {
    pill.addEventListener("click", () => {
      document.querySelectorAll("#category-filters .pill").forEach((p) => p.classList.remove("active"));
      pill.classList.add("active");
      selectedCategory = pill.dataset.category || "all";
      applyFilters();
    });
  });

  const eventForm = document.querySelector(".event-form");
  if (eventForm) {
    const startInput = eventForm.querySelector('input[name="start_time"]');
    const endInput = eventForm.querySelector('input[name="end_time"]');
    const validateEventTimes = () => {
      if (!startInput || !endInput) return;
      if (startInput.value && endInput.value && endInput.value <= startInput.value) {
        endInput.setCustomValidity("'End time' must be after 'Start time'.");
      } else {
        endInput.setCustomValidity("");
      }
    };
    startInput?.addEventListener("change", validateEventTimes);
    endInput?.addEventListener("change", validateEventTimes);
    eventForm.addEventListener("submit", validateEventTimes);
  }

  renderCalendar();
  applyFilters();
}

/**
 * Light / Dark theme toggle persisted in localStorage.
 */
function initThemeToggle() {
  const btn = document.getElementById("theme-toggle");
  const icon = document.getElementById("theme-icon");
  const label = document.getElementById("theme-label");
  if (!btn) return;

  const syncLabel = (theme) => {
    const isDark = theme === "dark";
    if (icon) icon.textContent = isDark ? "☀" : "☾";
    if (label) label.textContent = isDark ? "Light Mode" : "Dark Mode";
  };

  syncLabel(document.documentElement.getAttribute("data-theme") || "light");

  btn.addEventListener("click", () => {
    const current = document.documentElement.getAttribute("data-theme") === "dark" ? "dark" : "light";
    const next = current === "dark" ? "light" : "dark";
    document.documentElement.setAttribute("data-theme", next);
    localStorage.setItem("fp-theme", next);
    syncLabel(next);
  });
}

/**
 * Live matching check for Reset Password form.
 */
function initResetValidation() {
  const form = document.getElementById("reset-form");
  if (!form) return;
  const pw = form.querySelector('input[name="password"]');
  const confirmPw = form.querySelector('input[name="confirm_password"]');
  const confirmErr = form.querySelector('[data-error-for="confirm_password"]');
  if (!pw || !confirmPw || !confirmErr) return;

  const checkMatch = () => {
    if (!confirmPw.value) {
      confirmErr.textContent = "";
      confirmPw.classList.remove("is-invalid", "is-valid");
      return true;
    }
    if (pw.value !== confirmPw.value) {
      confirmErr.textContent = "Passwords do not match.";
      confirmPw.classList.add("is-invalid");
      confirmPw.classList.remove("is-valid");
      return false;
    }
    confirmErr.textContent = "";
    confirmPw.classList.remove("is-invalid");
    confirmPw.classList.add("is-valid");
    return true;
  };

  pw.addEventListener("input", checkMatch);
  confirmPw.addEventListener("input", checkMatch);
  form.addEventListener("submit", (e) => {
    if (!checkMatch()) {
      e.preventDefault();
      confirmPw.focus();
    }
  });
}

/**
 * Filter pills on Student dashboard for Faculty Availability.
 */
function initFacultyStatusFilters() {
  const bar = document.getElementById("faculty-status-filters");
  const table = document.getElementById("faculty-availability-table");
  if (!bar || !table) return;

  const rows = [...table.querySelectorAll("tr[data-status]")];
  bar.querySelectorAll(".pill").forEach((pill) => {
    pill.addEventListener("click", () => {
      bar.querySelectorAll(".pill").forEach((p) => p.classList.remove("active"));
      pill.classList.add("active");
      const status = pill.dataset.status;
      rows.forEach((row) => {
        row.style.display = status === "all" || row.dataset.status === status ? "" : "none";
      });
    });
  });
}

/**
 * Timetable day filter pills and Edit / Reschedule modals.
 */
function initTimetableTools() {
  const dayBar = document.getElementById("tt-day-filters");
  const weekGrid = document.getElementById("week-grid");
  if (dayBar && weekGrid) {
    const cols = [...weekGrid.querySelectorAll(".day-col")];
    dayBar.querySelectorAll(".pill").forEach((pill) => {
      pill.addEventListener("click", () => {
        dayBar.querySelectorAll(".pill").forEach((p) => p.classList.remove("active"));
        pill.classList.add("active");
        const day = pill.dataset.day;
        cols.forEach((col) => {
          col.style.display = day === "all" || col.dataset.day === day ? "" : "none";
        });
      });
    });
  }

  const closeAllModals = () => {
    document.querySelectorAll(".modal-backdrop.open").forEach((m) => {
      m.classList.remove("open");
      m.setAttribute("aria-hidden", "true");
    });
  };

  document.querySelectorAll("[data-close-modal]").forEach((btn) => {
    btn.addEventListener("click", closeAllModals);
  });

  document.querySelectorAll(".modal-backdrop").forEach((backdrop) => {
    backdrop.addEventListener("click", (e) => {
      if (e.target === backdrop) closeAllModals();
    });
  });

  document.addEventListener("keydown", (e) => {
    if (e.key === "Escape") closeAllModals();
  });

  const editModal = document.getElementById("edit-slot-modal");
  const editForm = document.getElementById("edit-slot-form");
  if (editModal && editForm) {
    document.querySelectorAll(".js-edit-slot").forEach((btn) => {
      btn.addEventListener("click", () => {
        editForm.action = btn.dataset.action;
        editForm.querySelector('[name="faculty_id"]').value = btn.dataset.faculty;
        editForm.querySelector('[name="subject"]').value = btn.dataset.subject;
        editForm.querySelector('[name="class_name"]').value = btn.dataset.class;
        editForm.querySelector('[name="room"]').value = btn.dataset.room;
        editForm.querySelector('[name="day"]').value = btn.dataset.day;
        editForm.querySelector('[name="start_time"]').value = btn.dataset.start;
        editForm.querySelector('[name="end_time"]').value = btn.dataset.end;
        editModal.classList.add("open");
        editModal.setAttribute("aria-hidden", "false");
      });
    });
  }

  const reschedModal = document.getElementById("reschedule-modal");
  const reschedForm = document.getElementById("reschedule-form");
  const reschedLabel = document.getElementById("reschedule-target-label");
  if (reschedModal && reschedForm) {
    document.querySelectorAll(".js-reschedule-slot").forEach((btn) => {
      btn.addEventListener("click", () => {
        reschedForm.action = btn.dataset.action;
        if (reschedLabel) reschedLabel.textContent = `Lecture: ${btn.dataset.label}`;
        reschedForm.querySelector('[name="new_day"]').value = btn.dataset.day;
        reschedForm.querySelector('[name="new_start_time"]').value = btn.dataset.start;
        reschedForm.querySelector('[name="new_end_time"]').value = btn.dataset.end;
        reschedForm.querySelector('[name="new_room"]').value = btn.dataset.room;
        reschedModal.classList.add("open");
        reschedModal.setAttribute("aria-hidden", "false");
      });
    });
  }
}
