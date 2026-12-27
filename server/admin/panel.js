const $ = (id) => document.getElementById(id)
const POLL_INTERVAL = 3000

let state = null
let shownCodes = ""
let busy = false

// REQUESTS

async function request(method, path, body) {
	const options = { method, headers: { "X-Requested-With": "admin" } }
	if (method !== "GET") {
		options.headers["Content-Type"] = "application/json"
		options.body = JSON.stringify(body || {})
	}
	const response = await fetch("/admin" + path, options)
	if (response.status === 401) {
		location.reload() // session expired, shows the login
		throw new Error("Nicht angemeldet")
	}
	if (!response.ok) throw new Error(`Fehler ${response.status}`)
	return response.status === 204 ? null : response.json()
}

function showMessage(text) {
	$("message").textContent = text
	$("message").hidden = !text
}

// Runs a change and then shows the new state
async function change(method, path, body) {
	if (busy) return
	busy = true
	try {
		await request(method, path, body)
		showState(await request("GET", "/api/state"))
		showMessage("")
	} catch (error) {
		showMessage("Das hat nicht geklappt: " + error.message)
	}
	busy = false
}

async function poll() {
	if (!document.hidden && !busy && !dragging) {
		try {
			const newState = await request("GET", "/api/state")
			if (!busy && !dragging) showState(newState)
			showMessage("")
		} catch (error) {
			showMessage("Keine Verbindung zum Server.")
		}
	}
	setTimeout(poll, POLL_INTERVAL)
}

// STATUS

function showState(newState) {
	state = newState
	$("enabled").setAttribute("aria-checked", state.enabled)
	$("enabled-text").textContent = !state.enabled
		? "Ausgeschaltet. Text aus FreeShow wird ignoriert, bis du wieder einschaltest."
		: state.live
			? "Läuft gerade."
			: "Eingeschaltet, wartet auf Text aus FreeShow."
	$("viewers").textContent = state.viewers
	$("freeshow").textContent = state.freeshow ? "verbunden" : "getrennt"
	$("translator").textContent = state.translator
	$("last-sentence").textContent = state.last_sentence || "–"
	showLanguages()
}

$("enabled").onclick = () => {
	if (state.enabled && state.live && !confirm("Die Übersetzung läuft gerade. Wirklich ausschalten?")) return
	change("PUT", "/api/enabled", { enabled: !state.enabled })
}
$("clear").onclick = () => {
	if (confirm("Den bisherigen Text bei allen Zuschauern entfernen?")) change("POST", "/api/clear")
}
$("logout").onclick = async () => {
	await request("POST", "/logout").catch(() => {})
	location.reload()
}

// LANGUAGES

function showLanguages() {
	const codes = JSON.stringify([state.languages.map((l) => l.code), state.addable])
	if (codes !== shownCodes) {
		// only rebuild when something changed, so buttons keep their focus while polling
		shownCodes = codes
		$("languages").replaceChildren(...state.languages.map(createLanguageRow))
		$("add").replaceChildren(
			...state.addable.map((l) => new Option(`${germanName(l.code)} – ${l.name}${l.available ? "" : " (nicht installiert)"}`, l.code))
		)
		$("add-form").hidden = !state.addable.length
	}
	for (const language of state.languages) {
		const details = []
		if (language.viewers) details.push(`${language.viewers} Zuschauer`)
		if (language.seconds !== null) details.push(`${formatNumber(language.seconds)} s pro Satz`)
		if (!language.available) details.push("nicht installiert")
		rowOf(language.code).querySelector(".details").textContent = details.join(" · ")
	}
	$("not-installed").hidden = state.languages.every((l) => l.available)
}

const rowOf = (code) => [...$("languages").children].find((row) => row.dataset.code === code)
const shownOrder = () => [...$("languages").children].map((row) => row.dataset.code)

function createLanguageRow({ code, name }, index) {
	const row = element("li", "language-row")
	row.dataset.code = code

	const handle = element("button", "handle", "⠿")
	handle.type = "button"
	handle.title = "Ziehen zum Verschieben"
	handle.setAttribute("aria-label", `${germanName(code)}, Position ${index + 1} von ${state.languages.length}. Mit den Pfeiltasten verschieben.`)
	handle.onpointerdown = (event) => startDrag(event, row, handle)
	handle.onkeydown = (event) => moveWithKeyboard(event, code)

	const label = element("div", "language-name")
	label.append(element("strong", "", name), element("span", "muted", ` ${germanName(code)}`), element("div", "details muted small"))

	const remove = element("button", "icon", "✕")
	remove.type = "button"
	remove.title = `${germanName(code)} entfernen`
	remove.setAttribute("aria-label", remove.title)
	remove.disabled = state.languages.length === 1
	remove.onclick = () => removeLanguage(code)

	row.append(handle, label, remove)
	return row
}

// Works with mouse, finger and pen. The other rows move around the dragged one, because
// moving the dragged row itself in the document would end the drag.
let dragging = false
function startDrag(event, row, handle) {
	if (event.button !== 0 || busy || dragging) return
	event.preventDefault()
	handle.focus()
	handle.setPointerCapture(event.pointerId)
	dragging = true
	row.classList.add("dragging")

	const list = $("languages")
	const startOffset = row.offsetTop
	const startY = event.clientY + window.scrollY
	let pointerY = event.clientY

	function update() {
		const distance = pointerY + window.scrollY - startY
		const middle = startOffset + distance + row.offsetHeight / 2
		let neighbor
		while ((neighbor = row.previousElementSibling) && middle < neighbor.offsetTop + neighbor.offsetHeight / 2) row.after(neighbor)
		while ((neighbor = row.nextElementSibling) && middle > neighbor.offsetTop + neighbor.offsetHeight / 2) list.insertBefore(neighbor, row)
		row.style.transform = `translateY(${startOffset + distance - row.offsetTop}px)`
	}

	// scroll along when dragging to the edge of the screen
	let frame = requestAnimationFrame(function scroll() {
		const speed = pointerY < 50 ? -8 : pointerY > window.innerHeight - 50 ? 8 : 0
		if (speed) {
			window.scrollBy(0, speed)
			update()
		}
		frame = requestAnimationFrame(scroll)
	})

	function finish(save) {
		cancelAnimationFrame(frame)
		handle.onpointermove = handle.onpointerup = handle.onlostpointercapture = handle.onpointercancel = null
		row.classList.remove("dragging")
		row.style.transform = ""
		dragging = false
		if (save) saveOrder(shownOrder())
		else redrawLanguages()
	}
	handle.onpointermove = (e) => {
		pointerY = e.clientY
		update()
	}
	handle.onpointerup = () => finish(true)
	handle.onpointercancel = handle.onlostpointercapture = () => finish(false)
}

async function moveWithKeyboard(event, code) {
	const step = { ArrowUp: -1, ArrowDown: 1 }[event.key]
	if (!step || dragging) return
	event.preventDefault()
	const codes = shownOrder()
	const from = codes.indexOf(code)
	if (busy || !codes[from + step]) return
	codes.splice(from + step, 0, codes.splice(from, 1)[0])
	await saveOrder(codes)
	rowOf(code).querySelector(".handle").focus()
}

async function saveOrder(codes) {
	if (codes.join() !== state.languages.map((l) => l.code).join()) await change("PUT", "/api/languages", { languages: codes })
	redrawLanguages() // if saving failed, this restores the real order
}

function redrawLanguages() {
	shownCodes = ""
	showLanguages()
}

function removeLanguage(code) {
	const { viewers } = state.languages.find((l) => l.code === code)
	if (viewers && !confirm(`${germanName(code)} hat gerade ${viewers} Zuschauer. Trotzdem entfernen?`)) return
	change("PUT", "/api/languages", { languages: state.languages.map((l) => l.code).filter((c) => c !== code) })
}

$("add-form").onsubmit = (event) => {
	event.preventDefault()
	if ($("add").value) change("PUT", "/api/languages", { languages: [...state.languages.map((l) => l.code), $("add").value] })
}

// STATISTICS

let events = []

async function loadStatistics() {
	$("statistics").classList.add("loading")
	try {
		events = await request("GET", "/api/events?days=" + $("days").value)
	} catch (error) {
		return showMessage("Statistik konnte nicht geladen werden: " + error.message)
	} finally {
		$("statistics").classList.remove("loading")
	}
	$("statistics").hidden = !events.length
	$("no-events").hidden = !!events.length
	if (!events.length) return

	const peaks = events.map((e) => e.peak)
	$("event-count").textContent = events.length
	$("event-peak").textContent = Math.max(...peaks)
	$("event-average").textContent = formatNumber(peaks.reduce((a, b) => a + b, 0) / peaks.length)
	showLanguageBars()
	$("events").replaceChildren(...events.map(createEventRow))
	selectEvent(events[0])
}

function showLanguageBars() {
	const minutes = {}
	for (const event of events) for (const l of event.languages) minutes[l.code] = (minutes[l.code] || 0) + l.minutes
	const sorted = Object.entries(minutes).sort((a, b) => b[1] - a[1])
	const most = sorted.length ? sorted[0][1] : 1
	$("language-bars").replaceChildren(
		...sorted.map(([code, value]) => {
			const row = element("div", "bar-row")
			const track = element("div", "bar-track")
			const bar = element("div", "bar")
			bar.style.width = `${(value / most) * 100}%`
			track.append(bar)
			row.append(element("span", "", germanName(code)), track, element("span", "bar-value", formatDuration(value)))
			return row
		})
	)
	if (!sorted.length) $("language-bars").textContent = "Noch keine Zuschauer."
}

function createEventRow(event) {
	const row = element("tr")
	const dateCell = element("td")
	const button = element("button", "link", formatDate(event.start))
	button.type = "button"
	button.onclick = () => {
		selectEvent(event)
		$("event-detail").scrollIntoView({ behavior: "smooth", block: "start" })
	}
	dateCell.append(button)
	row.append(
		dateCell,
		...[`${formatTime(event.start)}–${formatTime(event.end)}`, event.peak, formatNumber(event.average), event.sentences, event.failures].map((value) => element("td", "", value))
	)
	event.row = row
	return row
}

let selected = null
async function selectEvent(event) {
	selected = event
	events.forEach((e) => e.row.classList.toggle("selected", e === event))
	$("event-title").textContent = `${formatDate(event.start)}, ${formatTime(event.start)}–${formatTime(event.end)} Uhr`
	$("event-languages").replaceChildren(
		...event.languages.map((l) => {
			const row = element("tr")
			row.append(element("td", "", germanName(l.code)), element("td", "", l.peak), element("td", "", formatDuration(l.minutes)))
			return row
		})
	)
	$("event-quality").textContent =
		event.translate_ms === null
			? "Es wurde nichts übersetzt."
			: `${event.translations} Übersetzungen, im Schnitt ${formatNumber(event.translate_ms / 1000)} s, ${event.failures} fehlgeschlagen.`
	$("event-detail").hidden = false
	try {
		const timeline = await request("GET", `/api/timeline?start=${Math.max(event.start, event.end - 1440)}&end=${event.end}`)
		if (selected === event) drawChart(timeline)
	} catch (error) {
		$("chart").textContent = "Verlauf konnte nicht geladen werden."
	}
}

$("days").onchange = loadStatistics

// CHART: total viewers as one line, the tooltip lists the languages

const HEIGHT = 200
const PADDING = { left: 34, right: 14, top: 12, bottom: 24 }

function drawChart(timeline) {
	const totals = timeline.map((point) => Object.values(point.viewers).reduce((a, b) => a + b, 0))
	const width = Math.max(260, $("chart").clientWidth)
	const step = niceStep(Math.max(...totals, 1))
	const top = Math.max(step, Math.ceil(Math.max(...totals) / step) * step)
	const x = (i) => PADDING.left + (timeline.length > 1 ? i / (timeline.length - 1) : 0.5) * (width - PADDING.left - PADDING.right)
	const y = (value) => HEIGHT - PADDING.bottom - (value / top) * (HEIGHT - PADDING.top - PADDING.bottom)

	const root = svg("svg", { viewBox: `0 0 ${width} ${HEIGHT}`, width, height: HEIGHT, tabindex: 0, role: "img" })
	root.setAttribute("aria-label", `Verlauf der Zuschauer, höchstens ${Math.max(...totals)} gleichzeitig. Mit den Pfeiltasten einzelne Minuten ansehen.`)
	for (let value = 0; value <= top; value += step) {
		root.append(svg("line", { class: "grid", x1: PADDING.left, x2: width - PADDING.right, y1: y(value), y2: y(value) }))
		root.append(svg("text", { class: "tick", x: PADDING.left - 8, y: y(value) + 4, "text-anchor": "end" }, value))
	}
	const labels = Math.min(timeline.length, Math.floor(width / 90))
	for (let n = 0; n < labels; n++) {
		const i = Math.round((n / Math.max(1, labels - 1)) * (timeline.length - 1))
		const anchor = n === 0 ? "start" : n === labels - 1 ? "end" : "middle"
		root.append(svg("text", { class: "tick", x: x(i), y: HEIGHT - 6, "text-anchor": anchor }, formatTime(timeline[i].minute)))
	}
	const points = totals.map((value, i) => `${x(i)},${y(value)}`)
	root.append(svg("path", { class: "area", d: `M${x(0)},${y(0)}L${points.join("L")}L${x(totals.length - 1)},${y(0)}Z` }))
	root.append(svg("path", { class: "line", d: "M" + points.join("L") }))
	const crosshair = svg("line", { class: "crosshair", y1: PADDING.top, y2: HEIGHT - PADDING.bottom, visibility: "hidden" })
	const dot = svg("circle", { class: "dot", r: 5, visibility: "hidden" })
	root.append(crosshair, dot)

	const tooltip = element("div", "tooltip")
	tooltip.hidden = true
	let current = 0

	function show(i) {
		current = Math.max(0, Math.min(timeline.length - 1, i))
		for (const [name, value] of Object.entries({ x1: x(current), x2: x(current), visibility: "visible" })) crosshair.setAttribute(name, value)
		for (const [name, value] of Object.entries({ cx: x(current), cy: y(totals[current]), visibility: "visible" })) dot.setAttribute(name, value)
		const { minute, viewers } = timeline[current]
		const rows = Object.entries(viewers).sort((a, b) => b[1] - a[1])
		tooltip.replaceChildren(
			element("div", "muted", formatTime(minute) + " Uhr"),
			element("strong", "", `${totals[current]} Zuschauer`),
			...rows.map(([code, count]) => element("div", "", `${count} ${germanName(code)}`))
		)
		tooltip.hidden = false
		const left = x(current) + 12
		tooltip.style.left = `${left + tooltip.offsetWidth > width ? x(current) - tooltip.offsetWidth - 12 : left}px`
	}
	function hide() {
		tooltip.hidden = true
		crosshair.setAttribute("visibility", "hidden")
		dot.setAttribute("visibility", "hidden")
	}
	root.onpointermove = root.onpointerdown = (event) => {
		const position = (event.clientX - root.getBoundingClientRect().left - PADDING.left) / (width - PADDING.left - PADDING.right)
		show(Math.round(position * (timeline.length - 1)))
	}
	root.onpointerleave = root.onblur = hide
	root.onfocus = () => show(current)
	root.onkeydown = (event) => {
		const move = { ArrowLeft: -1, ArrowRight: 1 }[event.key]
		if (!move) return
		event.preventDefault()
		show(current + move)
	}
	$("chart").replaceChildren(root, tooltip)
	redraw = () => drawChart(timeline)
}

let redraw = null
let chartWidth = 0
window.addEventListener("resize", () => {
	if (redraw && $("chart").clientWidth !== chartWidth) redraw()
	chartWidth = $("chart").clientWidth
})

function niceStep(max) {
	return [1, 2, 5, 10, 20, 25, 50, 100, 200, 500, 1000].find((step) => max / step <= 4) || 1000
}

// HELPERS (textContent only, so text from outside is never executed as HTML)

function element(tag, className = "", text) {
	const node = document.createElement(tag)
	if (className) node.className = className
	if (text !== undefined) node.textContent = text
	return node
}

function svg(tag, attributes, text) {
	const node = document.createElementNS("http://www.w3.org/2000/svg", tag)
	for (const [name, value] of Object.entries(attributes)) node.setAttribute(name, value)
	if (text !== undefined) node.textContent = text
	return node
}

const languageNames = window.Intl && Intl.DisplayNames ? new Intl.DisplayNames(["de"], { type: "language" }) : null
function germanName(code) {
	try {
		return (languageNames && languageNames.of(code)) || code
	} catch (error) {
		return code
	}
}

const formatNumber = (value) => value.toLocaleString("de-DE", { maximumFractionDigits: 1 })
const formatDuration = (minutes) => (minutes < 60 ? `${minutes} min` : `${formatNumber(minutes / 60)} h`)
const formatDate = (minute) => new Date(minute * 60000).toLocaleDateString("de-DE", { weekday: "short", day: "2-digit", month: "2-digit", year: "numeric" })
const formatTime = (minute) => new Date(minute * 60000).toLocaleTimeString("de-DE", { hour: "2-digit", minute: "2-digit" })

poll()
loadStatistics()
