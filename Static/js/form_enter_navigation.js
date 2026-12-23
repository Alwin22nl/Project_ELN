function moveToNextFormField(form, currentField) {
    const fields = Array.from(
        form.querySelectorAll("input, select")
    ).filter(function (field) {
        return (
            field.type !== "hidden"
            && field.type !== "button"
            && field.type !== "submit"
            && field.type !== "reset"
            && !field.disabled
            && !field.readOnly
            && field.tabIndex >= 0
            && field.getClientRects().length > 0
        );
    });
    const currentIndex = fields.indexOf(currentField);
    const nextField = fields[currentIndex + 1];

    if (currentIndex >= 0 && nextField) {
        nextField.focus();
    }
}

document.addEventListener("keydown", function (event) {
    if (
        event.key !== "Enter"
        || event.defaultPrevented
        || event.isComposing
    ) {
        return;
    }

    const target = event.target;
    if (
        !target
        || typeof target.closest !== "function"
        || target.id === "globalSearch"
        || target.id === "batchSearchInput"
        || target.closest("textarea")
        || target.isContentEditable
    ) {
        return;
    }

    const form = target.closest("form");
    if (!form) {
        return;
    }

    event.preventDefault();

    const currentField = target.closest("input, select");
    if (currentField) {
        moveToNextFormField(form, currentField);
    }
}, true);
