// Starts FreeShow, sets up the connection to the OpenPew server inside it and exits.
// Started by start.sh with the path of FreeShow and whether it is already running.
const fs = require("fs")
const path = require("path")
const readline = require("readline/promises")
const { spawn } = require("child_process")
const { randomUUID } = require("crypto")

const PORT = 9222
const CONFIG_PATH = path.join(__dirname, "config.json")
const HOOK_PATH = path.join(__dirname, "..", "windows", "freeshow_hook.js")
const [app, running] = process.argv.slice(2)

const sleep = (ms) => new Promise((resolve) => setTimeout(resolve, ms))

function fail(text) {
	console.error(`\n${text}`)
	process.exit(1)
}

// Settings, asked for on first start. Only this user can read the file.
async function loadConfig() {
	let config
	if (fs.existsSync(CONFIG_PATH)) {
		try {
			config = JSON.parse(fs.readFileSync(CONFIG_PATH, "utf8"))
		} catch {
			fail("config.json cannot be read. Please correct it, or delete it and start again.")
		}
	} else {
		console.log("First start: please enter the connection to the server.")
		const input = readline.createInterface({ input: process.stdin, output: process.stdout })
		input.on("SIGINT", () => process.exit(1))
		config = {
			backend_url: (await input.question("Server address (e.g. https://translate.example.com): ")).trim(),
			key: (await input.question("FREESHOW_KEY (from the .env file on the server): ")).trim(),
		}
		input.close()
	}

	if (!/^https?:\/\//.test(config.backend_url)) fail("The server address must start with http:// or https://.")
	if (!config.key) fail("The key is missing. Please delete config.json and start again.")
	if (config.freeshow_path !== app) {
		config.freeshow_path = app
		fs.writeFileSync(CONFIG_PATH, JSON.stringify(config, null, "\t") + "\n", { mode: 0o600 })
	}
	fs.chmodSync(CONFIG_PATH, 0o600)
	return config
}

async function getWindows() {
	try {
		const response = await fetch(`http://127.0.0.1:${PORT}/json/list`, { signal: AbortSignal.timeout(3000) })
		const targets = await response.json()
		return targets.filter((t) => t.type === "page" && t.url.includes("public/index.html") && t.webSocketDebuggerUrl)
	} catch {
		return null
	}
}

function startFreeShow() {
	const env = { ...process.env }
	delete env.ELECTRON_RUN_AS_NODE
	const option = `--remote-debugging-port=${PORT}`
	// "open" makes macOS ask for the microphone in the name of FreeShow instead of the terminal
	const [command, args] = process.platform === "darwin" ? ["open", ["-a", app, "--args", option]] : [app, [option]]
	const child = spawn(command, args, { env, detached: true, stdio: "ignore", cwd: "/" })
	child.on("error", (error) => fail(`FreeShow could not be started: ${error.message}`))
	child.unref()
}

function runInWindow(target, expression) {
	return new Promise((resolve) => {
		const socket = new WebSocket(target.webSocketDebuggerUrl)
		const finish = (state) => {
			clearTimeout(timer)
			socket.close()
			resolve(state)
		}
		const timer = setTimeout(() => finish("not-ready"), 5000)
		socket.onopen = () => socket.send(JSON.stringify({ id: 1, method: "Runtime.evaluate", params: { expression, returnByValue: true } }))
		socket.onmessage = (e) => finish(JSON.parse(e.data).result?.result?.value ?? "not-ready")
		socket.onerror = () => finish("not-ready") // window is still loading or was closed
	})
}

async function main() {
	if (typeof WebSocket === "undefined") fail("This version of FreeShow is too old. Please update FreeShow.")
	const config = await loadConfig()

	if (!(await getWindows())) {
		if (running === "yes") {
			fail("FreeShow is already running, but without the connection option. Please close FreeShow completely and start this again.")
		}
		console.log("Starting FreeShow ...")
		startFreeShow()
	}

	const url = config.backend_url.replace(/\/+$/, "").replace(/^http/, "ws") + "/ws/freeshow"
	const hookConfig = JSON.stringify({ run: randomUUID(), url, key: config.key })
	const hook = fs.readFileSync(HOOK_PATH, "utf8").replaceAll("__CONFIG__", () => hookConfig)

	// FreeShow opens its windows one after another, so keep covering all windows for a while
	console.log("Setting up the connection to the translator ...")
	let states = []
	let connectedSince = 0
	const end = Date.now() + 90000
	while (Date.now() < end) {
		await sleep(1000)
		states = await Promise.all(((await getWindows()) ?? []).map((window) => runInWindow(window, hook)))

		if (states.includes("wrong-key")) fail("The server rejected the key. Please delete config.json, start again and enter the correct key.")
		if (states.includes("not-encrypted")) fail("The server only allows encrypted connections. Please enter an https:// address in config.json.")
		if (states.length && states.every((state) => state === "connected")) {
			connectedSince ||= Date.now()
			if (Date.now() - connectedSince >= 15000) {
				console.log("Done, FreeShow is connected to the server.")
				process.exit(0)
			}
		} else connectedSince = 0
	}

	if (states.includes("connecting")) {
		fail(`Cannot reach the server: ${config.backend_url}\nFreeShow keeps trying on its own. If the address is wrong, please correct it in config.json.`)
	}
	fail("FreeShow did not respond. Please close FreeShow completely and start again.")
}

main()
