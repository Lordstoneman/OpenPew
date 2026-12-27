// Runs inside FreeShow and sends the transcript to the SpeechTranslator server.
// Injected by start.ps1 on startup, which replaces __CONFIG__ with {run, url, key}.
(() => {
	const config = __CONFIG__
	if (!window.api || !window.api.receive || document.readyState !== "complete") return "not-ready"

	const old = window.__speechTranslator
	if (old && old.run === config.run) return old.state
	if (old) old.stop()

	const MAX_AGE = 60000 // discard text if the server was unreachable for this long
	const bridge = { run: config.run, state: "connecting", stop }
	window.__speechTranslator = bridge

	let socket = null
	let stopped = false
	let waitingForPong = false
	let queue = []

	function connect() {
		if (stopped) return
		waitingForPong = false
		const ws = (socket = new WebSocket(config.url))
		ws.onmessage = async (e) => {
			waitingForPong = false
			const message = JSON.parse(e.data)
			if (message.type === "login") {
				ws.send(JSON.stringify({ proof: await sign(message.nonce) }))
			} else if (message.type === "ready") {
				bridge.state = "connected"
				flush()
			}
		}
		ws.onclose = (e) => {
			if (stopped || ws !== socket) return
			if (e.code === 4401 || e.code === 4403) {
				bridge.state = e.code === 4401 ? "wrong-key" : "not-encrypted"
				return
			}
			bridge.state = "connecting"
			setTimeout(connect, 3000)
		}
	}

	// Proves to the server that we know the key. The key itself is never sent.
	async function sign(nonce) {
		const encoder = new TextEncoder()
		const key = await crypto.subtle.importKey("raw", encoder.encode(config.key), { name: "HMAC", hash: "SHA-256" }, false, ["sign"])
		const signature = await crypto.subtle.sign("HMAC", key, encoder.encode(nonce))
		return [...new Uint8Array(signature)].map((byte) => byte.toString(16).padStart(2, "0")).join("")
	}

	function send(message) {
		queue.push({ time: Date.now(), text: JSON.stringify(message) })
		flush()
	}

	function flush() {
		const now = Date.now()
		queue = queue.filter((m) => now - m.time < MAX_AGE)
		if (bridge.state !== "connected" || socket.readyState !== WebSocket.OPEN) return
		queue.forEach((m) => socket.send(m.text))
		queue = []
	}

	// Keeps the connection open through routers and proxies and detects dead connections
	const pingTimer = setInterval(() => {
		if (bridge.state !== "connected") return
		if (waitingForPong) {
			const dead = socket
			bridge.state = "connecting"
			socket = null
			dead.close()
			connect()
			return
		}
		waitingForPong = true
		if (socket.readyState === WebSocket.OPEN) socket.send('{"type":"ping"}')
	}, 20000)

	function stop() {
		stopped = true
		clearInterval(pingTimer)
		if (socket) socket.close()
	}

	window.api.receive("MAIN", (msg) => {
		if (stopped || !msg || !msg.data) return
		const data = msg.data
		if (msg.channel === "AI_STATUS") send({ type: "status", listening: data.state === "listening" })
		// interim: preliminary text that may still change. music: markers such as "[MUSIC PLAYING]"
		if (msg.channel !== "AI_TRANSCRIPT" || data.interim) return
		if (data.text && !data.music) send({ type: "text", text: data.text, glue: !!data.glue })
	}, "speechtranslator_bridge")

	connect()
	return bridge.state
})()
