/**
 * Moodle Cookie Relay — background script v1.1
 * 
 * Monitors the MoodleSession cookie and sends it to a local HTTP server.
 * Uses XMLHttpRequest instead of fetch() to avoid CSP/permission issues.
 */

const LOCAL_SERVER = "http://127.0.0.1:9847/cookie";
const MOODLE_DOMAINS = ["mestre.iessanclemente.net", ".iessanclemente.net"];

let lastSentCookie = null;
let checkInterval = null;

/**
 * Send cookie to local server using XMLHttpRequest (more compatible than fetch).
 */
function sendCookie(cookieValue) {
  return new Promise((resolve, reject) => {
    const xhr = new XMLHttpRequest();
    xhr.open("POST", LOCAL_SERVER, true);
    xhr.setRequestHeader("Content-Type", "application/json");
    
    xhr.onload = function() {
      if (xhr.status === 200) {
        console.log("[Moodle Cookie Relay] ✓ Sent successfully.");
        browser.browserAction.setBadgeText({ text: "✓" });
        browser.browserAction.setBadgeBackgroundColor({ color: "#4CAF50" });
        resolve(true);
      } else {
        console.warn(`[Moodle Cookie Relay] Server returned ${xhr.status}`);
        browser.browserAction.setBadgeText({ text: "!" });
        browser.browserAction.setBadgeBackgroundColor({ color: "#FF9800" });
        reject(new Error(`HTTP ${xhr.status}`));
      }
    };
    
    xhr.onerror = function() {
      console.error("[Moodle Cookie Relay] Network error — is the cookie server running?");
      browser.browserAction.setBadgeText({ text: "…" });
      browser.browserAction.setBadgeBackgroundColor({ color: "#9E9E9E" });
      reject(new Error("Network error"));
    };
    
    xhr.send(JSON.stringify({
      cookie: cookieValue,
      domain: "mestre.iessanclemente.net",
      timestamp: Date.now()
    }));
  });
}

/**
 * Read the MoodleSession cookie and send it to the local server.
 */
async function grabAndSend() {
  try {
    // Try multiple domain patterns
    let cookies = [];
    for (const domain of MOODLE_DOMAINS) {
      const found = await browser.cookies.getAll({
        domain: domain,
        name: "MoodleSession"
      });
      if (found.length > 0) {
        cookies = found;
        break;
      }
    }

    if (cookies.length === 0) {
      console.log("[Moodle Cookie Relay] No MoodleSession cookie found yet.");
      return;
    }

    const cookieValue = cookies[0].value;

    // Only send if it changed
    if (cookieValue === lastSentCookie) return;

    lastSentCookie = cookieValue;
    console.log(`[Moodle Cookie Relay] Found cookie (${cookieValue.substring(0, 16)}...), sending...`);

    await sendCookie(cookieValue);
  } catch (err) {
    console.error(`[Moodle Cookie Relay] Error: ${err.message}`);
  }
}

/**
 * Start monitoring. Check every 15 seconds for cookie changes.
 */
function startMonitoring() {
  if (checkInterval) clearInterval(checkInterval);
  
  // Initial check
  grabAndSend();
  
  // Periodic check (every 15s)
  checkInterval = setInterval(grabAndSend, 15000);
}

// Start on install and browser startup
browser.runtime.onInstalled.addListener(startMonitoring);
browser.runtime.onStartup.addListener(startMonitoring);

// Also start immediately when the extension loads
startMonitoring();

// Listen for cookie changes
browser.cookies.onChanged.addListener((changeInfo) => {
  if (changeInfo.cookie.name === "MoodleSession") {
    const domain = changeInfo.cookie.domain;
    if (MOODLE_DOMAINS.some(d => domain.includes(d.replace(".", "")) || domain === d)) {
      console.log(`[Moodle Cookie Relay] Cookie changed on ${domain}, grabbing...`);
      setTimeout(grabAndSend, 500);
    }
  }
});
