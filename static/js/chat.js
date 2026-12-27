// Shows new chat messages without reloading the page.
// The server builds the HTML and makes any text in it safe before sending it.
const thread = document.getElementById("thread");
let shown = null;

function scrollToNewest() {
  thread.scrollTop = thread.scrollHeight;
}

async function checkForMessages() {
  if (document.hidden) return; // don't ask while the tab is in the background
  try {
    const response = await fetch(thread.dataset.url);
    if (!response.ok || response.redirected) return; // for example, logged out
    const html = await response.text();
    if (html === shown) return;
    const nearBottom = thread.scrollHeight - thread.scrollTop - thread.clientHeight < 80;
    thread.innerHTML = html;
    if (shown !== null && nearBottom) scrollToNewest();
    shown = html;
  } catch {
    // No connection right now. The next check will try again.
  }
}

scrollToNewest();
checkForMessages();
setInterval(checkForMessages, 4000);
