(() => {
    const page = document.querySelector("#mat-plates");
    if (!page) return;

    const results = page.querySelector("#mat-results");
    const listError = page.querySelector("#mat-list-error");
    const searchForm = page.querySelector("#mat-search-form");
    const search = page.querySelector("#mat-search");
    const searchButton = searchForm.querySelector("button");
    const rowLimit = searchForm.elements.namedItem("rows");
    const filters = page.querySelectorAll("#mat-chips button");
    const addedPlates = new Set();
    let searchTimer;
    let searchRequest;

    function updateResults({ results: html, url, rows, selected_type: selectedType, type_counts: counts }) {
        results.innerHTML = html;
        listError.hidden = true;
        searchButton.value = selectedType ?? "";
        rowLimit.value = rows;
        for (const filter of filters) {
            filter.setAttribute("aria-pressed", String(filter.value === searchButton.value));
            filter.querySelector(".mat-cnt").textContent = counts[filter.value] || 0;
        }
        for (const row of results.querySelectorAll(".mat-row")) {
            row.classList.toggle("mat-row-new", addedPlates.has(row.dataset.plate));
        }

        window.history.replaceState(window.history.state, "", url);
        const editor = page.querySelector("#mat-form");
        if (editor) editor.action = `${url}#mat-editor`;
    }

    async function searchPlates() {
        const controller = new AbortController();
        searchRequest = controller;
        const url = new URL(searchForm.action);
        url.search = new URLSearchParams(new FormData(searchForm));
        url.searchParams.set("type", searchButton.value);
        try {
            const response = await fetch(url, {
                headers: { Accept: "application/json" },
                signal: controller.signal,
            });
            if (!response.ok) throw new Error();
            const data = await response.json();
            if (!controller.signal.aborted) updateResults(data);
        } catch {
            if (controller.signal.aborted) return;
            listError.textContent = page.dataset.listError;
            listError.hidden = false;
        }
    }

    function cancelSearch() {
        window.clearTimeout(searchTimer);
        searchRequest?.abort();
    }

    if (window.fetch && window.AbortController) {
        searchForm.addEventListener("submit", event => {
            event.preventDefault();
            cancelSearch();
            searchButton.value = event.submitter?.value ?? searchButton.value;
            searchPlates();
        });
        search.addEventListener("input", () => {
            cancelSearch();
            searchTimer = window.setTimeout(searchPlates, 200);
        });
    }
    results.addEventListener("change", event => {
        if (event.target.id === "select-rows") event.target.form.submit();
    });

    const toggle = page.querySelector("#mat-toggle");
    const toast = page.querySelector("#mat-toast");
    let toastTimer;

    function hideToast(notice) {
        const hadFocus = notice.contains(document.activeElement);
        notice.hidden = true;
        if (hadFocus) (toggle || search).focus();
    }

    for (const notice of page.querySelectorAll("[data-dismissable]")) {
        const dismiss = notice.querySelector("button");
        dismiss.hidden = false;
        dismiss.addEventListener("click", () => hideToast(notice));
        if (notice.hasAttribute("data-autohide")) {
            window.setTimeout(() => hideToast(notice), 6000);
        }
    }

    if (!toggle) return;

    const panel = page.querySelector("#mat-editor");
    const announcement = page.querySelector("#mat-announcement");
    const form = page.querySelector("#mat-form");
    const title = page.querySelector("#mat-form-title");
    const lead = page.querySelector("#mat-form-lead");
    const plate = form.elements.namedItem("plate");
    const mode = form.elements.namedItem("form_type");
    const plateId = form.elements.namedItem("plate_id");
    const accessTypes = Array.from(form.querySelectorAll('input[name="plate_type"]'));
    const submit = page.querySelector("#mat-submit");
    const cancel = page.querySelector("#mat-cancel");
    const session = page.querySelector("#mat-session");
    const addedList = session.querySelector(".mat-session-list");
    const errors = {
        plate: page.querySelector("#mat-plate-error"),
        plate_type: page.querySelector("#mat-type-error"),
        __all__: page.querySelector("#mat-form-error"),
    };
    let returnFocus = toggle;
    if (plateId.value) {
        returnFocus = results.querySelector(`[data-edit="${CSS.escape(plateId.value)}"]`) || toggle;
    }
    let saving = false;

    function setExpanded(open) {
        panel.classList.toggle("mat-open", open);
        panel.toggleAttribute("inert", !open);
        toggle.setAttribute("aria-expanded", String(open));
        toggle.querySelector("span").textContent = open ? toggle.dataset.close : toggle.dataset.add;
    }

    function showErrors(fields = {}) {
        for (const [field, container] of Object.entries(errors)) {
            container.textContent = (fields[field] || []).map(error => error.message).join(" ");
        }
        plate.setAttribute("aria-invalid", String(Boolean(fields.plate)));
        for (const option of accessTypes) {
            option.setAttribute("aria-invalid", String(Boolean(fields.plate_type)));
        }
    }

    function showSessionResult() {
        const total = addedList.childElementCount;
        if (!total) return;

        window.clearTimeout(toastTimer);
        toast.hidden = false;
        const message = total === 1
            ? page.dataset.successOne
            : page.dataset.successMany.replace("{total}", total);
        toast.querySelector("span").textContent = message;
        announcement.textContent = message;
        toastTimer = window.setTimeout(() => hideToast(toast), 6000);

        addedList.replaceChildren();
        session.hidden = true;
        session.querySelector("strong").textContent = "";
    }

    function openEditor(source, row) {
        showSessionResult();
        showErrors();
        returnFocus = source;
        const editing = Boolean(row);
        mode.value = editing ? "edit" : "add";
        plateId.value = editing ? source.dataset.edit : "";
        plate.value = editing ? row.querySelector(".mat-plate").textContent : "";
        for (const option of accessTypes) {
            option.checked = editing && option.value === row.dataset.type;
        }

        title.textContent = editing ? form.dataset.editTitle : form.dataset.newTitle;
        lead.hidden = editing;
        submit.textContent = editing ? form.dataset.save : toggle.dataset.add;
        cancel.textContent = form.dataset.cancel;
        setExpanded(true);
        plate.focus();
    }

    function closeEditor() {
        if (saving) return;
        setExpanded(false);
        showSessionResult();
        (returnFocus.isConnected ? returnFocus : toggle).focus();
    }

    toggle.addEventListener("click", event => {
        event.preventDefault();
        if (panel.classList.contains("mat-open")) {
            closeEditor();
        } else {
            openEditor(toggle);
        }
    });

    cancel.addEventListener("click", event => {
        event.preventDefault();
        closeEditor();
    });

    page.addEventListener("keydown", event => {
        if (event.key === "Escape" && panel.classList.contains("mat-open")) {
            event.preventDefault();
            closeEditor();
        }
    });

    results.addEventListener("click", event => {
        const edit = event.target.closest("[data-edit]");
        if (!edit || event.ctrlKey || event.metaKey || event.shiftKey || event.altKey) return;
        event.preventDefault();
        if (!saving) openEditor(edit, edit.closest("tr"));
    });

    function recordAddition(data) {
        const template = document.createElement("template");
        template.innerHTML = data.row;
        const row = template.content.querySelector(".mat-row");
        addedPlates.add(row.dataset.plate);
        const badge = document.createElement("span");
        badge.className = row.querySelector(".mat-pill").className;
        badge.classList.replace("mat-pill", "mat-mini");
        badge.append(row.querySelector(".mat-dot").cloneNode(), row.querySelector(".mat-plate").textContent);
        addedList.append(badge);
        const total = addedList.childElementCount;
        session.hidden = false;
        const message = total === 1
            ? page.dataset.addedOne
            : page.dataset.addedMany.replace("{total}", total);
        session.querySelector("strong").textContent = message;
        announcement.textContent = message;
        cancel.textContent = toggle.dataset.close;

        plate.value = "";
        search.value = "";
        cancelSearch();
        updateResults(data);
        plate.focus();
    }

    form.addEventListener("submit", async event => {
        if (mode.value === "edit" || !window.fetch) return;

        event.preventDefault();
        if (saving) return;

        showErrors();
        saving = true;
        submit.disabled = true;
        try {
            const response = await fetch(form.action, {
                method: "POST",
                headers: { Accept: "application/json" },
                body: new FormData(form),
            });
            if (response.status === 400) {
                const { errors: fields } = await response.json();
                showErrors(fields);
                if (fields.plate) plate.focus();
                else if (fields.plate_type) accessTypes[0].focus();
            } else if (response.status === 201) {
                recordAddition(await response.json());
            } else {
                throw new Error();
            }
        } catch {
            showErrors({ __all__: [{ message: page.dataset.requestError }] });
            plate.focus();
        } finally {
            saving = false;
            submit.disabled = false;
        }
    });

    if (panel.classList.contains("mat-open")) {
        (errors.plate_type.textContent && !errors.plate.textContent ? accessTypes[0] : plate).focus();
    }
})();
