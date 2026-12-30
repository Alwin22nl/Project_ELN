const resultsForm = document.getElementById("curability-results-form");
const rowRequests = new WeakMap();
const rowSummaries = new WeakMap();

function addBatchRow() {
    const template = document.getElementById("batch-row-template");
    const row = template.content.firstElementChild.cloneNode(true);
    const summary = document.getElementById("conditions-summary-template").content.firstElementChild.cloneNode(true);
    rowSummaries.set(row, summary);
    document.getElementById("batch-body").appendChild(row);
    document.getElementById("conditions-summaries").appendChild(summary);
}

document.getElementById("add-row").addEventListener("click", addBatchRow);

document.getElementById("refresh-conditions").addEventListener("click", function() {
    resultsForm.querySelectorAll(".batch-row").forEach(updateConditions);
});

document.addEventListener("click", function(event) {
    if (event.target.classList.contains("remove-row")) {
        const row = event.target.closest("tr");
        const request = rowRequests.get(row);
        if (request) {
            clearTimeout(request.timer);
            request.controller.abort();
            rowRequests.delete(row);
        }
        rowSummaries.get(row).remove();
        rowSummaries.delete(row);
        row.remove();
    }
});

function showConditionsStatus(row, message) {
    const summary = rowSummaries.get(row);
    const select = row.querySelector(".sample-select");
    summary.querySelector(".conditions-batch").textContent = select.value
        ? select.selectedOptions[0].textContent.trim()
        : "Batch niet geselecteerd";
    summary.querySelector(".conditions-status").textContent = message;
    summary.hidden = false;
}

function updateConditions(row) {
    const previous = rowRequests.get(row);
    if (previous) {
        clearTimeout(previous.timer);
        previous.controller.abort();
    }
    const state = { controller: new AbortController(), timer: null };
    rowRequests.set(row, state);

    const select = row.querySelector(".sample-select");
    const afterstorage = row.querySelector(".afterstorage-id");
    const token = row.querySelector(".conditions-token");
    const summaryCard = rowSummaries.get(row);
    const status = summaryCard.querySelector(".conditions-status");
    const day1 = row.querySelector('[name="day_1[]"]');
    const day7 = row.querySelector('[name="day_7[]"]');
    const fields = {
        "24h": [row.querySelector('[name="temp_day1[]"]'), row.querySelector('[name="rh_day1[]"]')],
        "7d": [row.querySelector('[name="temp_day7[]"]'), row.querySelector('[name="rh_day7[]"]')]
    };
    token.value = "";
    Object.values(fields).flat().forEach(field => { field.value = ""; });
    status.textContent = "";
    summaryCard.hidden = true;
    if (!select.value || (!day1.value && !day7.value)) {
        return;
    }

    showConditionsStatus(row, "Logboekgegevens berekenen...");
    state.timer = setTimeout(async function() {
        const params = new URLSearchParams({
            sample_id: select.value,
            afterstorage_id: afterstorage.value
        });
        try {
            const response = await fetch(`${resultsForm.dataset.conditionsUrl}?${params}`, {
                signal: state.controller.signal,
                headers: { "Accept": "application/json" }
            });
            if (!response.ok) {
                let message = "Berekening niet beschikbaar";
                if ((response.headers.get("content-type") || "").includes("application/json")) {
                    const errorData = await response.json();
                    message = errorData.error || message;
                }
                throw new Error(message);
            }
            const data = await response.json();
            if (rowRequests.get(row) !== state) return;
            const summary = document.createDocumentFragment();
            for (const [stage, input] of [["24h", day1], ["7d", day7]]) {
                if (!input.value) continue;
                const result = data[stage];
                const period = document.createElement("div");
                period.className = "conditions-period";
                const heading = document.createElement("div");
                heading.className = "conditions-period-heading";
                heading.textContent = `${stage === "24h" ? "24 uur" : "7 dagen"} · ${result.count} ${result.count === 1 ? "meting" : "metingen"}`;
                const dates = document.createElement("div");
                dates.className = "conditions-period-dates";
                dates.textContent = `${result.start} – ${result.end}`;
                period.append(heading, dates);
                if (result.count < 2) {
                    const warning = document.createElement("div");
                    warning.className = "conditions-period-warning";
                    warning.textContent = "Minimaal twee logboekmetingen vereist.";
                    period.appendChild(warning);
                } else {
                    fields[stage][0].value = result.temperature;
                    fields[stage][1].value = result.humidity;
                }
                summary.appendChild(period);
            }
            status.replaceChildren(summary);
            if (day1.value && day7.value && data["24h"].count >= 2 && data["7d"].count >= 2) {
                token.value = data.token;
            }
        } catch (error) {
            if (error.name !== "AbortError" && rowRequests.get(row) === state) {
                status.textContent = `Berekening mislukt: ${error.message}. Probeer opnieuw.`;
            }
        }
    }, 250);
}

document.addEventListener("change", function(event) {
    if (event.target.classList.contains("sample-select")) {
        const row = event.target.closest("tr");
        const selected = event.target.options[event.target.selectedIndex];
        row.querySelector(".afterstorage-id").value = selected.dataset.afterstorage || "";
        updateConditions(row);
    }
});

document.addEventListener("input", function(event) {
    if (event.target.name === "day_1[]" || event.target.name === "day_7[]") {
        updateConditions(event.target.closest("tr"));
    }
});

resultsForm.addEventListener("submit", function(event) {
    for (const row of resultsForm.querySelectorAll(".batch-row")) {
        if (!row.querySelector(".conditions-token").value) {
            event.preventDefault();
            showConditionsStatus(
                row,
                "Controleer de berekening: beide perioden vereisen minimaal twee metingen."
            );
            return;
        }
    }
});

window.addEventListener("load", function() {
    const savedRows = JSON.parse(document.getElementById("curability-form-data").textContent);
    if (!savedRows.length) {
        addBatchRow();
        return;
    }
    for (const saved of savedRows) {
        addBatchRow();
        const row = document.getElementById("batch-body").lastElementChild;
        const select = row.querySelector(".sample-select");
        const option = Array.from(select.options).find(item =>
            item.value === saved.sample_id
            && (item.dataset.afterstorage || "") === saved.afterstorage_id
        );
        if (option) {
            option.selected = true;
        } else if (saved.sample_id) {
            const unavailable = new Option("Batch niet meer beschikbaar", saved.sample_id);
            unavailable.dataset.afterstorage = saved.afterstorage_id;
            select.add(unavailable);
            unavailable.selected = true;
        }
        row.querySelector(".afterstorage-id").value = saved.afterstorage_id;
        row.querySelector('[name="day_1[]"]').value = saved.day_1;
        row.querySelector('[name="day_7[]"]').value = saved.day_7;
        row.querySelector('[name="remark[]"]').value = saved.remark;
        updateConditions(row);
    }
});
