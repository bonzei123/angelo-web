document.addEventListener('DOMContentLoaded', function () {
    // Globale Variablen für den Zustand
    let isScanLocked = false;
    let audioPlayer = null;

    // Referenzen zu den HTML-Elementen
    const statusElement = document.getElementById('status');
    const readerElement = document.getElementById('reader');
    const stopButton = document.getElementById('stopButton');

    // Funktion, um die UI in den "Bereit"-Zustand zu versetzen
    function resetUI() {
        statusElement.textContent = 'Bereit für den nächsten Scan';
        statusElement.className = 'status-box';
        readerElement.style.borderColor = 'var(--border-color)';
        stopButton.style.display = 'none';
    }

    // Event-Listener für den Stop-Button
    stopButton.addEventListener('click', () => {
        if (audioPlayer) {
            audioPlayer.pause();
            audioPlayer = null;
            isScanLocked = false;
            resetUI();
            statusElement.textContent = 'Musik gestoppt.';
        }
    });

    // Funktion bei einem erfolgreichen Scan
    function onScanSuccess(decodedText, decodedResult) {
        if (isScanLocked) {
            return;
        }

        let extractedCode = null;

        // Extraktion des 'c'-Parameters aus der URL
        try {
            const url = new URL(decodedText);
            const params = new URLSearchParams(url.search);
            if (params.has('c')) {
                extractedCode = params.get('c');
            } else {
                throw new Error("URL-Parameter 'c' fehlt.");
            }
        } catch (e) {
            // Fallback: Wenn es keine URL ist, nimm den direkten Text
            extractedCode = decodedText.trim();
        }

        if (!extractedCode) {
            console.warn("Ungültiger QR-Code gescannt.");
            return;
        }

        isScanLocked = true;

        if (audioPlayer) {
            audioPlayer.pause();
        }

        // State: Loading / Processing
        statusElement.textContent = 'Code erkannt, verarbeite...';
        statusElement.className = 'status-box scan-info';
        readerElement.style.borderColor = 'var(--accent-info)';

        // API-Call an das FastAPI-Backend
        fetch('/api/play', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ code: extractedCode }),
        })
        .then(response => {
            if (!response.ok) {
                return response.json().then(errData => {
                    throw new Error(errData.detail || `HTTP Error ${response.status}`);
                });
            }
            return response.json();
        })
        .then(data => {
            if (data.success) {
                // State: Playing
                audioPlayer = new Audio(data.audio_url);
                audioPlayer.play();

                statusElement.textContent = '🎶 Spielt jetzt...';
                statusElement.className = 'status-box scan-success';
                readerElement.style.borderColor = 'var(--accent-success)';
                stopButton.style.display = 'block';

                audioPlayer.addEventListener('ended', () => {
                    audioPlayer = null;
                    isScanLocked = false;
                    resetUI();
                });
            } else {
                throw new Error("Unbekannter Serverfehler.");
            }
        })
        .catch(error => {
            // State: Error
            console.error('Fehler:', error);
            statusElement.textContent = `Fehler: ${error.message}`;
            statusElement.className = 'status-box scan-error';
            readerElement.style.borderColor = 'var(--accent-error)';

            // Lock-Release bei Fehler nach 3 Sekunden
            setTimeout(() => {
                isScanLocked = false;
                resetUI();
            }, 3000);
        });
    }

    // Initialisierung des Scanners
    const html5QrcodeScanner = new Html5Qrcode('reader');
    const config = {
        fps: 10,
        qrbox: { width: 250, height: 250 },
        rememberLastUsedCamera: true
    };

    html5QrcodeScanner.start({ facingMode: "environment" }, config, onScanSuccess)
        .catch(err => {
            console.error(`Scanner konnte nicht gestartet werden: ${err}`);
            statusElement.textContent = 'Kamera-Zugriff fehlgeschlagen.';
            statusElement.className = 'status-box scan-error';
        });
});