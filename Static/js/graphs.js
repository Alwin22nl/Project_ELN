(() => {
    const dataElement = document.getElementById("ambient-readings-data");
    const yearElement = document.getElementById("graph-year");
    const ns = "http://www.w3.org/2000/svg";

    function element(name, attributes, text) {
        const node = document.createElementNS(ns, name);
        for (const [key, value] of Object.entries(attributes)) node.setAttribute(key, value);
        if (text !== undefined) node.textContent = text;
        return node;
    }

    function yearStart(year, month = 0) {
        const result = new Date(0);
        result.setUTCFullYear(year, month, 1);
        result.setUTCHours(0, 0, 0, 0);
        return result.getTime();
    }

    function draw(id, readings, field, unit, year) {
        const chart = document.getElementById(id);
        if (!chart || !readings.length) return;
        const left = 64, right = 980, top = 20, bottom = 250;
        const values = readings.map(item => Number(item[field]));
        let min = values.reduce((a, b) => Math.min(a, b));
        let max = values.reduce((a, b) => Math.max(a, b));
        const padding = min === max ? Math.max(Math.abs(min) * 0.05, 1) : (max - min) * 0.08;
        min -= padding;
        max += padding;
        const start = yearStart(year), end = yearStart(year + 1);
        const x = item => left + (Date.parse(item.recorded_at + "Z") - start) / (end - start) * (right - left);
        const y = item => bottom - (Number(item[field]) - min) / (max - min) * (bottom - top);
        chart.setAttribute("viewBox", "0 0 1000 300");
        chart.append(element("line", {x1: left, y1: top, x2: left, y2: bottom, class: "axis"}));
        chart.append(element("line", {x1: left, y1: bottom, x2: right, y2: bottom, class: "axis"}));
        chart.append(element("text", {x: (left + right) / 2, y: 295, "text-anchor": "middle"}, "Datum"));
        chart.append(element("text", {
            x: 14, y: (top + bottom) / 2, "text-anchor": "middle",
            transform: `rotate(-90 14 ${(top + bottom) / 2})`
        }, unit));
        for (let i = 0; i <= 4; i++) {
            const value = min + (max - min) * i / 4;
            const pos = bottom - (bottom - top) * i / 4;
            chart.append(element("text", {x: left - 8, y: pos + 4, "text-anchor": "end"}, value.toFixed(1)));
        }
        const months = ["jan", "feb", "mrt", "apr", "mei", "jun", "jul", "aug", "sep", "okt", "nov", "dec"];
        months.forEach((month, i) => {
            const pos = left + (yearStart(year, i) - start) / (end - start) * (right - left);
            chart.append(element("text", {x: pos, y: 272, "text-anchor": "middle"}, month));
        });
        if (readings.length === 1) {
            chart.append(element("text", {
                x: (left + right) / 2, y: (top + bottom) / 2, "text-anchor": "middle"
            }, `Eén meetwaarde: ${readings[0][field]} ${unit}`));
        } else {
            chart.append(element("polyline", {
                points: readings.map(item => `${x(item)},${y(item)}`).join(" "),
                class: "line"
            }));
        }
    }

    if (dataElement && yearElement) {
        const readings = JSON.parse(dataElement.textContent);
        const year = Number(yearElement.value);
        draw("temperature-chart", readings, "temperature", "°C", year);
        draw("humidity-chart", readings, "humidity", "% RH", year);
    }

    const container = document.getElementById("ambient-import");
    if (!container) return;
    const button = document.getElementById("ambient-import-button");
    const progress = document.getElementById("ambient-import-progress");
    const status = document.getElementById("ambient-import-status");
    let requestedId = null;
    let submitting = false;

    async function refresh() {
        try {
            const response = await fetch(container.dataset.statusUrl, {cache: "no-store"});
            if (!response.ok) throw new Error("Importstatus niet beschikbaar");
            const data = await response.json();
            const job = data.request;
            const active = job && (job.status === "queued" || job.status === "running");
            progress.value = job ? job.progress : 0;
            button.disabled = submitting || Boolean(active && data.available);
            if (active && !data.available) {
                status.textContent = "Importstatus niet beschikbaar. Probeer de import opnieuw.";
            } else if (!job) {
                status.textContent = "Klaar om het logboek te importeren.";
            } else {
                const labels = {queued: "In wachtrij", running: "Bezig", succeeded: "Voltooid", failed: "Mislukt"};
                status.textContent = `${labels[job.status]}: ${job.progress}%${job.message ? " — " + job.message : ""}`;
            }
            if (requestedId && job && job.request_id === requestedId && job.status === "succeeded") {
                window.location.reload();
                return;
            }
            if (requestedId && job && job.request_id === requestedId && job.status === "failed") {
                requestedId = null;
            }
        } catch (error) {
            button.disabled = true;
            status.textContent = "Importstatus kon niet worden opgehaald.";
            console.error(error);
        }
        window.setTimeout(refresh, 2000);
    }

    button.addEventListener("click", async () => {
        submitting = true;
        button.disabled = true;
        status.textContent = "Import aanvragen…";
        try {
            const response = await fetch(container.dataset.importUrl, {
                method: "POST",
                headers: {"X-CSRF-Token": container.dataset.csrf}
            });
            if (!response.ok) {
                const contentType = response.headers.get("content-type") || "";
                const data = contentType.includes("application/json") ? await response.json() : {};
                throw new Error(data.error || "Import aanvragen mislukt; controleer je toegang.");
            }
            const data = await response.json();
            requestedId = data.request_id;
        } catch (error) {
            status.textContent = error.message;
            console.error(error);
        } finally {
            submitting = false;
        }
    });
    refresh();
})();
