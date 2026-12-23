// Zotero plugin: looks for the PDFs of the entries that literature-evidence-map puts into the group of its name.
//
// After every finished sync, and once after the start, one pass goes through that group: each entry without a file is
// searched as «Find Full Text» does it, and tagged when nothing is found. Zotero's automatic sync carries both back;
// the sync after a pass starts another one, which searches only what failed or is new.
// The plugin opens no window, stores nothing of its own and touches no other library.

const GROUP = "literature-evidence-map";
const TAG = "no-pdf-found"; // the tool reads it: such an entry is left for the step by hand
const PAUSE = 5000; // ms between two entries, to spare the publishers

let observer = null;
let running = false;
let again = false; // a sync finished during the pass
let stopped = false;

function log(message) {
  Zotero.debug(`${GROUP}: ${message}`);
}

// The entry while it still waits for a search, else false; it may be deleted, filled or tagged at any time.
function waiting(id) {
  const item = Zotero.Items.get(id);
  return item && !item.deleted && item.isRegularItem() && !item.numFileAttachments() && !item.hasTag(TAG) && item;
}

// «Find Full Text» without its captcha window. Zotero.Attachments asks for that window in the options of its own
// this.downloadFile(), so the search runs on an object that inherits everything and answers that one call without the
// request; a captcha then fails like any other download. Zotero's own object, and the user's own searches, stay as they are.
function findFile(item) {
  const downloadFile = (url, path, options) => Zotero.Attachments.downloadFile(url, path, { ...options, shouldDisplayCaptcha: false });
  return Object.create(Zotero.Attachments, { downloadFile: { value: downloadFile } }).addAvailableFile(item);
}

// Zotero answers «nothing found» also without a network. doi.org is where its search starts, so ask whether that answers.
async function connected() {
  try {
    await Zotero.HTTP.request("HEAD", "https://doi.org/", { noCache: true, errorDelayMax: 0 });
    return true;
  } catch (error) {
    return error.status > 0 && error.status < 500;
  }
}

async function pass() {
  const group = Zotero.Groups.getAll().find(candidate => candidate.name.toLowerCase() === GROUP);
  if (!group || !group.editable || !group.filesEditable) return;
  await group.waitForDataLoad("item");
  const ids = (await Zotero.Items.getAll(group.libraryID, true)).map(item => item.id).filter(waiting);
  for (const [index, id] of ids.entries()) {
    if (index) await new Promise(done => setTimeout(done, PAUSE));
    if (stopped) return;
    try {
      const item = waiting(id);
      if (!item) continue;
      if (await findFile(item)) {
        log(`file found for entry ${item.key}`);
        continue;
      }
      if (!(await connected())) {
        log("no connection, the next sync starts a new pass");
        return;
      }
      if (stopped || !waiting(id)) continue;
      item.addTag(TAG);
      await item.saveTx();
      log(`nothing found for entry ${item.key}`);
    } catch (error) {
      log(`entry ${id} failed: ${error}`);
    }
  }
}

// Run one pass at a time; any number of calls during a pass lead to one further pass.
async function look() {
  again = true;
  if (running) return;
  running = true;
  while (again && !stopped) {
    again = false;
    try {
      await pass();
    } catch (error) {
      log(`pass failed: ${error}`);
    }
  }
  running = false;
}

function startup() {
  stopped = false;
  // Zotero waits for a promise that notify() or startup() returns, so neither returns the pass.
  const notify = event => {
    if (event === "finish") look();
  };
  observer = Zotero.Notifier.registerObserver({ notify }, ["sync"], GROUP);
  Zotero.uiReadyPromise.then(look);
}

function shutdown() {
  stopped = true;
  Zotero.Notifier.unregisterObserver(observer);
}

// Zotero warns about a plugin without these.
function install() {}
function uninstall() {}
function onMainWindowLoad() {}
function onMainWindowUnload() {}
