function addBatchRow() {
    const template =
        document.getElementById("batch-row-template");

    const clone =
        template.content.cloneNode(true);

    document
        .getElementById("batch-body")
        .appendChild(clone);
}


document
    .getElementById("add-row")
    .addEventListener("click", addBatchRow);


document.addEventListener("click", function(event) {

    if (event.target.classList.contains("remove-row")) {
        event.target.closest("tr").remove();
    }

});


document.addEventListener("change", function(event) {

    if (event.target.classList.contains("sample-select")) {

        const selected =
            event.target.options[
                event.target.selectedIndex
            ];

        const row =
            event.target.closest("tr");

        row
            .querySelector(".afterstorage-id")
            .value =
            selected.dataset.afterstorage || "";
    }

});

const temperatureHumidityFields = new Set([
    "temp_day1[]",
    "rh_day1[]",
    "temp_day7[]",
    "rh_day7[]"
]);

document.addEventListener("keydown", function(event) {
    if (
        (event.code !== "Space" && event.key !== " ")
        || event.defaultPrevented
    ) {
        return;
    }

    const field = event.target;
    if (
        !(field instanceof HTMLInputElement)
        || !temperatureHumidityFields.has(field.name)
        || field.value.includes("±")
    ) {
        return;
    }

    const selectionStart = field.selectionStart;
    const selectionEnd = field.selectionEnd;
    if (
        selectionStart === null
        || selectionEnd === null
        || !field.value.slice(0, selectionStart).trim()
    ) {
        return;
    }

    event.preventDefault();
    field.setRangeText(" ± ", selectionStart, selectionEnd, "end");
});

window.onload = function() {
    addBatchRow();
};