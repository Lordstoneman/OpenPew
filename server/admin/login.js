const form = document.getElementById("form")
const password = document.getElementById("password")
const error = document.getElementById("error")
const button = form.querySelector("button")

const MESSAGES = {
	401: "Falsches Passwort.",
	429: "Zu viele Versuche. Bitte in 15 Minuten noch einmal probieren.",
}

document.getElementById("insecure").hidden = window.isSecureContext

form.onsubmit = async (event) => {
	event.preventDefault()
	button.disabled = true
	error.textContent = ""
	try {
		const response = await fetch("/admin/login", {
			method: "POST",
			headers: { "Content-Type": "application/json", "X-Requested-With": "admin" },
			body: JSON.stringify({ password: password.value }),
		})
		if (response.ok) return location.reload()
		error.textContent = MESSAGES[response.status] || "Anmeldung fehlgeschlagen."
	} catch (e) {
		error.textContent = "Server nicht erreichbar."
	}
	button.disabled = false
	password.select()
}
