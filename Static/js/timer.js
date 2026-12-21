const timerBox = document.getElementById("skinformation-timer");
const timerDisplay = document.getElementById("timer-display");
const timerStatus = document.getElementById("timer-status");
const timerButtons = Array.from(
    timerBox.querySelectorAll(".timer-buttons button")
);
const timerUrl = timerBox.dataset.timerUrl;
const timerDraftId = timerBox.dataset.draftId;

let elapsedSeconds = Number(timerBox.dataset.elapsedSeconds) || 0;
let startedAtMilliseconds = timerBox.dataset.startedAt
    ? Date.parse(timerBox.dataset.startedAt)
    : null;
let serverTimeOffsetMilliseconds =
    Date.parse(timerBox.dataset.serverNow) - Date.now();
let timerInterval = null;
let timerRequestInProgress = false;

if (Number.isNaN(serverTimeOffsetMilliseconds)) {
    serverTimeOffsetMilliseconds = 0;
}

function syncServerClock(serverNow) {
    const parsedServerTime = Date.parse(serverNow);
    if (Number.isNaN(parsedServerTime)) {
        throw new Error("De serverklok kon niet worden gesynchroniseerd.");
    }

    serverTimeOffsetMilliseconds = parsedServerTime - Date.now();
}

function getServerTimeMilliseconds() {
    return Date.now() + serverTimeOffsetMilliseconds;
}

function getElapsedSeconds() {
    if (startedAtMilliseconds === null) {
        return elapsedSeconds;
    }

    return elapsedSeconds + Math.max(
        0,
        Math.floor(
            (getServerTimeMilliseconds() - startedAtMilliseconds) / 1000
        )
    );
}

function updateTimerDisplay() {
    const seconds = getElapsedSeconds();
    const hours = Math.floor(seconds / 3600);
    const minutes = Math.floor((seconds % 3600) / 60);
    const remainder = seconds % 60;

    timerDisplay.textContent =
        String(hours).padStart(2, "0") + ":" +
        String(minutes).padStart(2, "0") + ":" +
        String(remainder).padStart(2, "0");
}

function syncTimerInterval() {
    if (startedAtMilliseconds !== null && timerInterval === null) {
        timerInterval = window.setInterval(updateTimerDisplay, 1000);
    } else if (startedAtMilliseconds === null && timerInterval !== null) {
        window.clearInterval(timerInterval);
        timerInterval = null;
    }
}

async function updateTimer(action) {
    if (timerRequestInProgress) {
        return;
    }

    timerRequestInProgress = true;
    timerButtons.forEach(button => {
        button.disabled = true;
    });
    timerStatus.textContent = "Timer wordt bijgewerkt...";

    try {
        const response = await fetch(timerUrl, {
            method: "POST",
            cache: "no-store",
            keepalive: true,
            headers: {
                "Content-Type": "application/json",
                "Accept": "application/json"
            },
            body: JSON.stringify({
                draft_id: timerDraftId,
                action: action
            })
        });
        const state = await response.json();

        if (!response.ok) {
            throw new Error(state.error || "HTTP error " + response.status);
        }

        syncServerClock(state.server_now);
        elapsedSeconds = Number(state.timer_elapsed_seconds) || 0;
        startedAtMilliseconds = state.timer_started_at
            ? Date.parse(state.timer_started_at)
            : null;
        if (
            startedAtMilliseconds !== null
            && Number.isNaN(startedAtMilliseconds)
        ) {
            throw new Error("De opgeslagen starttijd van de timer is ongeldig.");
        }

        syncTimerInterval();
        updateTimerDisplay();
        timerStatus.textContent = startedAtMilliseconds === null
            ? "Timer gestopt."
            : "Timer loopt; de tijd blijft doorlopen als u de pagina verlaat.";
    } catch (error) {
        console.error("Skinformation timer kon niet worden bijgewerkt:", error);
        timerStatus.textContent =
            "Timer kon niet worden opgeslagen. Controleer uw verbinding.";
    } finally {
        timerRequestInProgress = false;
        timerButtons.forEach(button => {
            button.disabled = false;
        });
    }
}

document.getElementById("start-timer").addEventListener("click", function () {
    updateTimer("start");
});

document.getElementById("stop-timer").addEventListener("click", function () {
    updateTimer("stop");
});

document.getElementById("reset-timer").addEventListener("click", function () {
    updateTimer("reset");
});

if (startedAtMilliseconds !== null) {
    timerStatus.textContent =
        "Timer loopt; de tijd blijft doorlopen als u de pagina verlaat.";
}
syncTimerInterval();
updateTimerDisplay();
