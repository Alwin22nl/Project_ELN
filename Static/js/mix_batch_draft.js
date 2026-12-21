document.addEventListener("DOMContentLoaded", function () {
    const form = document.getElementById("mix-batch-form");
    const status = document.getElementById("mix-draft-status");
    const reload = document.getElementById("mix-draft-reload");
    const revision = form.elements.draft_revision;
    const filter = document.getElementById("mix-product-filter");
    const product = document.getElementById("mix-product");
    const fields = [
        "batch_nr", "product_id", "mix_date", "initial_weight_kg",
        "initial_weight_expression", "initial_vtmo_kg", "moisture_ppm", "remark"
    ];
    let conflict = form.dataset.draftConflict === "true";
    let dirty = false;
    let changeVersion = 0;
    let timer = null;
    let flushPromise = null;
    let submitting = false;
    let submissionPending = false;
    let allowLeave = false;
    const originalFilterValue = filter.value;

    function snapshot() {
        const data = {};
        for (const name of fields) {
            data[name] = form.elements[name].value;
        }
        data.initial_weight_kg = data.initial_weight_expression || data.initial_weight_kg;
        return data;
    }

    let savedSnapshot = JSON.stringify(snapshot());

    function updateProductValidity() {
        const option = product.selectedOptions[0];
        product.setCustomValidity(
            option && option.dataset.stale === "true"
                ? "Selecteer een beschikbaar product."
                : ""
        );
    }

    function scheduleSave() {
        if (conflict) {
            return;
        }
        dirty = true;
        changeVersion++;
        status.textContent = "Wijzigingen nog niet opgeslagen...";
        clearTimeout(timer);
        timer = setTimeout(flushDraft, 500);
    }

    function flushDraft() {
        clearTimeout(timer);
        timer = null;
        if (flushPromise) {
            return flushPromise;
        }
        flushPromise = (async function () {
            while (dirty && !conflict) {
                const data = snapshot();
                const version = changeVersion;
                status.textContent = "Concept wordt opgeslagen...";
                try {
                    const response = await fetch(form.dataset.draftUrl, {
                        method: "POST",
                        headers: {"Content-Type": "application/json", "Accept": "application/json"},
                        body: JSON.stringify({revision: revision.value, data}),
                        keepalive: true
                    });
                    if (response.status === 409) {
                        conflict = true;
                        status.textContent = "Het concept is door iemand anders gewijzigd. Kopieer uw invoer en laad de pagina opnieuw.";
                        reload.hidden = false;
                        return false;
                    }
                    if (!response.ok || response.redirected) {
                        throw new Error("HTTP " + response.status);
                    }
                    const result = await response.json();
                    if (typeof result.revision !== "string" || !/^\d+$/.test(result.revision)) {
                        throw new Error("Ongeldig conceptantwoord");
                    }
                    revision.value = result.revision;
                    savedSnapshot = JSON.stringify(data);
                    dirty = version !== changeVersion;
                    if (!dirty) {
                        status.textContent = "Concept opgeslagen.";
                    }
                } catch (error) {
                    console.error("Karl-Fischer concept opslaan mislukt:", error);
                    status.textContent = "Concept opslaan is mislukt. Controleer uw verbinding en probeer het opnieuw.";
                    return false;
                }
            }
            return !conflict;
        })().finally(function () {
            flushPromise = null;
        });
        return flushPromise;
    }

    form.addEventListener("input", function (event) {
        if (fields.includes(event.target.name)) {
            scheduleSave();
        }
    });
    form.addEventListener("change", function (event) {
        if (event.target === product) {
            updateProductValidity();
        }
        if (fields.includes(event.target.name) && JSON.stringify(snapshot()) !== savedSnapshot) {
            scheduleSave();
        }
    });

    form.addEventListener("submit", async function (event) {
        if (event.defaultPrevented || submitting) {
            return;
        }
        event.preventDefault();
        if (submissionPending) {
            return;
        }
        if (conflict) {
            status.textContent = "Kopieer uw invoer en laad de pagina opnieuw voordat u opslaat.";
            reload.hidden = false;
            return;
        }
        submissionPending = true;
        try {
            // Let the browser finish the original submission before requesting another one.
            await new Promise(resolve => setTimeout(resolve, 0));
            if (JSON.stringify(snapshot()) !== savedSnapshot && !dirty) {
                scheduleSave();
            }
            if (await flushDraft() && form.reportValidity()) {
                submitting = true;
                try {
                    form.requestSubmit();
                } finally {
                    submitting = false;
                }
            }
        } finally {
            submissionPending = false;
        }
    });

    filter.addEventListener("change", async function () {
        if (await flushDraft()) {
            allowLeave = true;
            filter.form.submit();
        } else {
            filter.value = originalFilterValue;
        }
    });

    reload.addEventListener("click", function () {
        allowLeave = true;
    });

    document.addEventListener("click", async function (event) {
        const link = event.target.closest("a[href]");
        if (
            !link || link === reload || event.defaultPrevented || event.button !== 0
            || event.ctrlKey || event.metaKey || event.shiftKey || event.altKey
            || link.target || link.origin !== window.location.origin
            || (!dirty && !flushPromise && !conflict)
        ) {
            return;
        }
        event.preventDefault();
        if (await flushDraft()) {
            allowLeave = true;
            window.location.assign(link.href);
        }
    });

    window.addEventListener("beforeunload", function (event) {
        if (!allowLeave && (dirty || flushPromise || conflict)) {
            event.preventDefault();
            event.returnValue = "";
        }
    });
    window.addEventListener("pagehide", function () {
        if (dirty && !flushPromise && !conflict) {
            flushDraft();
        }
    });

    updateProductValidity();
});
