const MIN_VISIBLE = 3
const MAX_VISIBLE = 4

const list = document.getElementById("languages")
const moreButton = document.getElementById("more")
let links = []
let expanded = false

async function showLanguages() {
	const languages = await (await fetch("/api/languages")).json()
	links = languages.map(({ code, name }) => {
		const link = document.createElement("a")
		link.className = "language"
		link.href = "/" + encodeURIComponent(code)
		link.lang = code
		link.textContent = name

		const label = document.createElement("span")
		label.textContent = code
		link.append(label)
		list.append(link)
		return link
	})
	updateVisible()
}

// Show as many languages as fit on the screen without scrolling, between MIN_VISIBLE and MAX_VISIBLE
function updateVisible() {
	if (expanded) return
	for (let count = MAX_VISIBLE; count >= MIN_VISIBLE; count--) {
		links.forEach((link, i) => (link.hidden = i >= count))
		moreButton.hidden = links.length <= count
		if (document.documentElement.scrollHeight <= window.innerHeight) break
	}
}

moreButton.onclick = () => {
	expanded = true
	const firstNew = links.find((link) => link.hidden)
	links.forEach((link) => (link.hidden = false))
	moreButton.hidden = true
	// the button is gone, so keep keyboard users where they were
	if (firstNew) firstNew.focus({ preventScroll: true })
}

window.addEventListener("resize", updateVisible)

showLanguages().catch(() => (list.textContent = "Server nicht erreichbar. Bitte Seite neu laden."))
