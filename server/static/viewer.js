// Other languages get the English messages
const TEXTS = {
	ar: { connecting: "جارٍ الاتصال…", live: "مباشر", paused: "الترجمة متوقفة مؤقتًا", failed: "الترجمة غير متاحة حاليًا" },
	en: { connecting: "Connecting…", live: "Live", paused: "Translation is paused", failed: "Translation is currently unavailable" },
	es: { connecting: "Conectando…", live: "En directo", paused: "La traducción está en pausa", failed: "Traducción no disponible en este momento" },
	fa: { connecting: "در حال اتصال…", live: "زنده", paused: "ترجمه متوقف شده است", failed: "ترجمه در حال حاضر در دسترس نیست" },
	fr: { connecting: "Connexion…", live: "En direct", paused: "La traduction est en pause", failed: "Traduction momentanément indisponible" },
	it: { connecting: "Connessione…", live: "In diretta", paused: "La traduzione è in pausa", failed: "Traduzione al momento non disponibile" },
	pl: { connecting: "Łączenie…", live: "Na żywo", paused: "Tłumaczenie jest wstrzymane", failed: "Tłumaczenie jest obecnie niedostępne" },
	pt: { connecting: "A ligar…", live: "Em direto", paused: "A tradução está em pausa", failed: "Tradução indisponível de momento" },
	ro: { connecting: "Se conectează…", live: "În direct", paused: "Traducerea este întreruptă", failed: "Traducerea nu este disponibilă momentan" },
	ru: { connecting: "Подключение…", live: "Прямой эфир", paused: "Перевод приостановлен", failed: "Перевод сейчас недоступен" },
	tr: { connecting: "Bağlanıyor…", live: "Canlı", paused: "Çeviri duraklatıldı", failed: "Çeviri şu anda kullanılamıyor" },
	uk: { connecting: "Підключення…", live: "Наживо", paused: "Переклад призупинено", failed: "Переклад зараз недоступний" },
}
const WORDS_PER_PARAGRAPH = 35
const MAX_PARAGRAPHS = 60

const language = decodeURIComponent(location.pathname.slice(1))
const texts = TEXTS[language] || TEXTS.en
const status = document.getElementById("status")
const output = document.getElementById("output")
const soundButton = document.getElementById("sound")

// These languages are written without spaces, so the browser splits the words
const spaceless = /^(zh|ja|th|lo|km|my)\b/.test(language)
const wordSegmenter = spaceless && window.Intl && Intl.Segmenter ? new Intl.Segmenter(language, { granularity: "word" }) : null

document.documentElement.lang = language
let retryDelay = 1000

// CONNECTION
// The server only translates languages someone is watching, so the page disconnects while it is not visible.

const HIDDEN_DISCONNECT_DELAY = 30000
const SILENCE_LIMIT = 60000 // the server sends something at least every 25 s

let socket = null
let retryTimer = null
let hiddenTimer = null
let hiddenSince = 0
let lastMessageTime = 0
let isLive = false

function connect() {
	disconnect()
	status.textContent = texts.connecting
	lastMessageTime = Date.now()
	const protocol = location.protocol === "https:" ? "wss:" : "ws:"
	socket = new WebSocket(`${protocol}//${location.host}/ws/viewer/${encodeURIComponent(language)}`)

	socket.onmessage = (event) => {
		retryDelay = 1000
		lastMessageTime = Date.now()
		const message = JSON.parse(event.data)
		if (message.type === "history") showHistory(message)
		if (message.type === "entry") {
			addEntry(message.entry)
			speak(message.entry.translated)
			status.textContent = message.entry.translated ? texts.live : texts.failed
		}
		if ("live" in message) {
			status.textContent = message.live ? texts.live : texts.paused
			isLive = message.live
			keepScreenOn(isLive)
		}
	}
	socket.onclose = (event) => {
		if (event.code === 4404) {
			location.href = "/" // this language is no longer offered
			return
		}
		socket = null
		status.textContent = texts.connecting
		// randomized so that not everyone reconnects at once after a restart
		retryTimer = setTimeout(connect, retryDelay * (0.5 + Math.random()))
		retryDelay = Math.min(retryDelay * 2, 15000)
	}
}

function disconnect() {
	clearTimeout(retryTimer)
	if (!socket) return
	socket.onmessage = socket.onclose = null
	socket.close()
	socket = null
}

function onVisibilityChange() {
	clearTimeout(hiddenTimer)
	if (document.hidden) {
		hiddenSince = Date.now()
		showAllWords()
		// with sound on, someone may be listening in the background
		if (!soundOn) hiddenTimer = setTimeout(disconnect, HIDDEN_DISCONNECT_DELAY)
	} else if (!socket || Date.now() - hiddenSince > 10000) {
		// phones often drop connections when locked without the page noticing
		retryDelay = 1000
		connect()
	} else {
		keepScreenOn(isLive) // the lock ends as soon as the page is hidden
	}
}

document.addEventListener("visibilitychange", onVisibilityChange)
// Leaving the page, and returning with the back button (the page then comes from the cache)
window.addEventListener("pagehide", disconnect)
window.addEventListener("pageshow", (event) => event.persisted && !document.hidden && connect())
// Switching between Wi-Fi and mobile data
window.addEventListener("online", () => (!document.hidden || soundOn) && connect())
setInterval(() => {
	if (socket && Date.now() - lastMessageTime > SILENCE_LIMIT) connect()
}, 10000)

// Keep the screen on while reading along. Only works over HTTPS and not in every browser.
let screenLock = null
async function keepScreenOn(on) {
	if (!("wakeLock" in navigator)) return
	try {
		if (on && !document.hidden && (!screenLock || screenLock.released)) {
			screenLock = await navigator.wakeLock.request("screen")
		} else if (!on && screenLock) {
			await screenLock.release()
			screenLock = null
		}
	} catch (error) {
		// not allowed in power saving mode, for example
	}
}

// DISPLAY: flowing text with words appearing at a steady pace, the original in small print below
// (textContent and text nodes only, so received text is never executed as HTML)

const reducedMotion = matchMedia("(prefers-reduced-motion: reduce)")
let pendingWords = [] // { word, original, entry }, not shown yet
let wordTimer = null
let paragraph = null // { translated, original }
let shownEntry = null
let shownSession = null
let lastId = 0

function showHistory({ session, entries }) {
	showAllWords()
	if (session !== shownSession) {
		shownSession = session
		lastId = 0
		paragraph = shownEntry = null
		output.textContent = ""
	}
	// after an interruption only add what is missing, so the reading position is kept
	entries.filter((entry) => entry.id > lastId).forEach(queueWords)
	showAllWords()
}

function addEntry(entry) {
	queueWords(entry)
	// browsers throttle timers in the background, so show everything right away
	if (document.hidden || reducedMotion.matches) showAllWords()
	else if (!wordTimer) showNextWord()
}

function queueWords(entry) {
	lastId = entry.id
	const words = splitWords(entry.translated || entry.original)
	const originalWords = entry.translated ? entry.original.split(/\s+/).filter(Boolean) : []
	// reveal the original proportionally so both texts finish at the same time
	const share = originalWords.length / words.length
	words.forEach((word, i) => {
		const original = originalWords.slice(Math.round(i * share), Math.round((i + 1) * share))
		pendingWords.push({ word, original, entry })
	})
}

function splitWords(text) {
	const words = text.split(/\s+/).filter(Boolean)
	if (!wordSegmenter) return words
	return Array.from(wordSegmenter.segment(text), (part) => part.segment)
}

function showNextWord() {
	wordTimer = null
	if (!pendingWords.length) return
	showWord(pendingWords.shift())
	// the more words are waiting, the faster, so the display does not fall behind
	const delay = Math.min(250, Math.max(30, 4000 / (pendingWords.length + 1)))
	wordTimer = setTimeout(showNextWord, delay)
}

function showAllWords() {
	clearTimeout(wordTimer)
	wordTimer = null
	pendingWords.splice(0).forEach(showWord)
}

function showWord({ word, original, entry }) {
	// only scroll along if the reader has not scrolled up
	const atBottom = output.scrollHeight - output.scrollTop - output.clientHeight < 60

	if (entry !== shownEntry) {
		shownEntry = entry
		if (!paragraph || entry.pause || isParagraphFull()) startParagraph()
	}
	appendWord(paragraph.translated, word, entry.translated ? "word" : "word untranslated", wordSegmenter ? "" : " ")
	original.forEach((originalWord) => appendWord(paragraph.original, originalWord, "word", " "))

	if (atBottom) output.scrollTop = output.scrollHeight
}

function appendWord(line, word, className, separator) {
	const span = document.createElement("span")
	span.className = className
	span.textContent = word
	line.append(span, separator)
}

function isParagraphFull() {
	// only break after a finished sentence
	const line = paragraph.translated
	return line.childElementCount >= WORDS_PER_PARAGRAPH && /[.!?…。！？؟۔।]["'“”»«)]*\s*$/.test(line.textContent)
}

function startParagraph() {
	paragraph = { translated: document.createElement("p"), original: document.createElement("p") }
	paragraph.original.className = "original"
	paragraph.translated.dir = paragraph.original.dir = "auto" // Arabic, Persian etc. from right to left
	const block = document.createElement("div")
	block.className = "paragraph"
	block.append(paragraph.translated, paragraph.original)
	output.append(block)
	while (output.childElementCount > MAX_PARAGRAPHS) output.firstElementChild.remove()
}

// READ ALOUD

let soundOn = false
let speaking = 0

function speak(text) {
	if (!soundOn || !text) return
	if (speaking >= 3) {
		// too far behind: skip the backlog
		speechSynthesis.cancel()
		speaking = 0
	}
	const utterance = new SpeechSynthesisUtterance(text)
	utterance.lang = language
	utterance.onend = utterance.onerror = () => (speaking = Math.max(0, speaking - 1))
	speaking++
	speechSynthesis.speak(utterance)
}

soundButton.hidden = !("speechSynthesis" in window)
soundButton.onclick = () => {
	soundOn = !soundOn
	speechSynthesis.cancel()
	speaking = 0
	// phones only allow sound that starts directly from a tap
	if (soundOn) speechSynthesis.speak(new SpeechSynthesisUtterance(""))
	soundButton.textContent = soundOn ? "🔊" : "🔇"
	soundButton.setAttribute("aria-pressed", soundOn)
}

// tabs opened in the background only connect once they are viewed
if (!document.hidden) connect()
