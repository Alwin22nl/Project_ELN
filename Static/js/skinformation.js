const skinformationForm = document.getElementById("skinformation-form");
const batchTemplate = document.getElementById("batch-row-template");
const batchBody = document.getElementById("batch-body");
const draftStatus = document.getElementById("draft-save-status");
const staleWarning = document.getElementById("draft-stale-warning");
const draftId = skinformationForm.querySelector('[name="draft_id"]').value;
const draftSaveUrl = skinformationForm.dataset.draftSaveUrl;
const draftDataElement = document.getElementById("skinformation-draft-rows");

let draftRows = [];
let draftDirty = false;
let draftChangeVersion = 0;
let draftSaveTimer = null;
let draftSavePromise = null;

try {
    const savedRows = JSON.parse(draftDataElement.textContent || "[]");
    if (!Array.isArray(savedRows)) {
        throw new Error("Stored Skinformation draft rows must be an array.");
    }
    draftRows = savedRows;
} catch (error) {
    console.error("Could not read the Skinformation draft:", error);
    draftStatus.textContent = "Het opgeslagen concept kon niet worden gelezen.";
}

function findSampleOption(select, sampleId, afterstorageId) {
    return Array.from(select.options).find(option =>
        option.value === sampleId
        && (option.dataset.afterstorage || "") === afterstorageId
    );
}

function restoreRow(data) {
    const fragment = batchTemplate.content.cloneNode(true);
    const row = fragment.querySelector(".batch-row");
    const sampleSelect = row.querySelector(".sample-select");
    const afterstorageInput = row.querySelector(".afterstorage-id");
    const sampleId = String(data.sample_id || "");
    const afterstorageId = String(data.afterstorage_id || "");

    if (sampleId) {
        let option = findSampleOption(
            sampleSelect,
            sampleId,
            afterstorageId
        );

        if (!option) {
            option = document.createElement("option");
            option.value = sampleId;
            option.dataset.afterstorage = afterstorageId;
            option.dataset.stale = "true";
            option.dataset.displayName = String(
                data.display_name || ("Batch " + sampleId)
            );
            option.textContent =
                option.dataset.displayName + " (niet meer beschikbaar)";
            sampleSelect.appendChild(option);
        }

        option.selected = true;
    }

    afterstorageInput.value = afterstorageId;
    row.querySelector('[name="tack_free_time[]"]').value =
        data.tack_free_time || "";
    row.querySelector('[name="temp_tack_free_time[]"]').value =
        data.temp_tack_free_time || "";
    row.querySelector('[name="rh_tack_free_time[]"]').value =
        data.rh_tack_free_time || "";
    row.querySelector('[name="skinformation_time[]"]').value =
        data.skinformation_time || "";
    row.querySelector('[name="temp_skinformation_time[]"]').value =
        data.temp_skinformation_time || "";
    row.querySelector('[name="rh_skinformation_time[]"]').value =
        data.rh_skinformation_time || "";
    row.querySelector('[name="remark[]"]').value = data.remark || "";

    batchBody.appendChild(fragment);
}

function addBatchRow() {
    batchBody.appendChild(batchTemplate.content.cloneNode(true));
    updateStaleWarning();
}

function updateAfterstorageForRow(row) {
    const sampleSelect = row.querySelector(".sample-select");
    const selectedOption = sampleSelect.options[sampleSelect.selectedIndex];
    row.querySelector(".afterstorage-id").value =
        selectedOption ? selectedOption.dataset.afterstorage || "" : "";
    updateStaleWarning();
}

function updateStaleWarning() {
    const hasStaleSelection = Array.from(
        batchBody.querySelectorAll(".sample-select")
    ).some(select => {
        const selectedOption = select.options[select.selectedIndex];
        return selectedOption && selectedOption.dataset.stale === "true";
    });

    staleWarning.hidden = !hasStaleSelection;
}

function readDraftRows() {
    return Array.from(batchBody.querySelectorAll(".batch-row")).map(row => {
        const sampleSelect = row.querySelector(".sample-select");
        const selectedOption =
            sampleSelect.options[sampleSelect.selectedIndex];
        const sampleId = sampleSelect.value;
        const remark = row.querySelector('[name="remark[]"]').value;

        return {
            sample_id: sampleId,
            afterstorage_id: row.querySelector(".afterstorage-id").value,
            display_name: sampleId && selectedOption
                ? selectedOption.dataset.displayName
                    || selectedOption.textContent.trim().replace(
                        /\s+\(niet meer beschikbaar\)$/,
                        ""
                    )
                : "",
            tack_free_time:
                row.querySelector('[name="tack_free_time[]"]').value,
            temp_tack_free_time:
                row.querySelector('[name="temp_tack_free_time[]"]').value,
            rh_tack_free_time:
                row.querySelector('[name="rh_tack_free_time[]"]').value,
            skinformation_time:
                row.querySelector('[name="skinformation_time[]"]').value,
            temp_skinformation_time:
                row.querySelector('[name="temp_skinformation_time[]"]').value,
            rh_skinformation_time:
                row.querySelector('[name="rh_skinformation_time[]"]').value,
            remark
        };
    });
}

async function sendDraftSnapshot(snapshot, version) {
    const response = await fetch(draftSaveUrl, {
        method: "POST",
        cache: "no-store",
        keepalive: true,
        headers: {
            "Content-Type": "application/json",
            "Accept": "application/json"
        },
        body: JSON.stringify({
            draft_id: draftId,
            rows: snapshot
        })
    });

    const result = await response.json();
    if (!response.ok) {
        throw new Error(result.error || "HTTP error " + response.status);
    }

    if (version === draftChangeVersion) {
        draftDirty = false;
        draftStatus.textContent = "Concept opgeslagen.";
    }
}

async function flushDraft() {
    if (draftSaveTimer !== null) {
        clearTimeout(draftSaveTimer);
        draftSaveTimer = null;
    }
    if (!draftDirty) {
        return true;
    }
    if (draftSavePromise) {
        try {
            await draftSavePromise;
        } catch (error) {
            return false;
        }
        return draftDirty ? flushDraft() : true;
    }

    const snapshot = readDraftRows();
    const version = draftChangeVersion;
    draftStatus.textContent = "Concept wordt opgeslagen...";
    const currentSavePromise = sendDraftSnapshot(snapshot, version);
    draftSavePromise = currentSavePromise;

    try {
        await currentSavePromise;
        return !draftDirty;
    } catch (error) {
        console.error("Skinformation concept kon niet worden opgeslagen:", error);
        draftStatus.textContent =
            "Concept opslaan is mislukt. Controleer uw verbinding en probeer het opnieuw.";
        return false;
    } finally {
        if (draftSavePromise === currentSavePromise) {
            draftSavePromise = null;
        }
        if (draftDirty && draftChangeVersion !== version) {
            window.setTimeout(flushDraft, 0);
        }
    }
}

function scheduleDraftSave() {
    draftDirty = true;
    draftChangeVersion += 1;
    draftStatus.textContent = "Wijzigingen nog niet opgeslagen...";
    if (draftSaveTimer !== null) {
        clearTimeout(draftSaveTimer);
    }
    draftSaveTimer = window.setTimeout(flushDraft, 500);
}

document.getElementById("add-row").addEventListener("click", function () {
    addBatchRow();
    scheduleDraftSave();
});

document.addEventListener("click", function (event) {
    const removeButton = event.target.closest(".remove-row");
    if (!removeButton) {
        return;
    }

    removeButton.closest(".batch-row").remove();
    updateStaleWarning();
    scheduleDraftSave();
});

skinformationForm.addEventListener("change", function (event) {
    if (event.target.classList.contains("sample-select")) {
        updateAfterstorageForRow(event.target.closest(".batch-row"));
    }
    scheduleDraftSave();
});

skinformationForm.addEventListener("input", scheduleDraftSave);

document.addEventListener("click", async function (event) {
    const link = event.target.closest("a[href]");
    if (
        !link
        || !draftDirty
        || link.target
        || link.origin !== window.location.origin
        || link.pathname === window.location.pathname
    ) {
        return;
    }

    event.preventDefault();
    const saved = await flushDraft();
    if (saved) {
        window.location.assign(link.href);
    }
});

window.addEventListener("pagehide", function () {
    if (draftSaveTimer !== null) {
        clearTimeout(draftSaveTimer);
        draftSaveTimer = null;
    }
    if (draftDirty && !draftSavePromise) {
        flushDraft();
    }
});

if (draftRows.length > 0) {
    draftRows.forEach(restoreRow);
} else {
    addBatchRow();
}
updateStaleWarning();
