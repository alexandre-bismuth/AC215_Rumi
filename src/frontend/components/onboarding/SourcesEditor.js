// What the user shares about their work: documents, accounts, notes, any page, and a description
// in their own words. Step 1 of onboarding ("welcome"), and the account's sources page ("account").
// Each source is read and saved as soon as it's added; the description is saved by Continue in
// onboarding, or by its own Save button on the account page.
// GitHub, Notion and Slack are connected through their own sign-in pages (app/connect/), shown
// only when the API has their app set up; the page then comes back here with the outcome.
// "use client": files are picked and dropped, and the list changes, in the browser.
"use client";

import { usePathname, useRouter } from "next/navigation";
import { useEffect, useRef, useState, useTransition } from "react";
import { addLink, addNotes, addScholar, cancelSlack, importSlack, removeSource, saveDescription, searchScholar } from "@/app/welcome/actions";
import { Button, Field, Icon, Notice, buttonClasses } from "@/components/ui";
import ProviderLogo from "./ProviderLogo";
import SourceRow, { Spinner } from "./SourceRow";

const MAX_FILE_BYTES = 20 * 1024 * 1024; // as the API (connectors.MAX_FILE_BYTES)
const NOTES_CHARS = 100_000; // what the API keeps of a source
const DESCRIPTION_MAX = 1000;
const SLACK_CHANNELS = 10; // as the API (connect_slack.CHANNELS)

// The documents the API reads (connectors.FILE_TYPES), and what it says of any other.
const FILE_TYPES = [".pdf", ".docx", ".pptx", ".odt", ".odp", ".txt", ".md", ".markdown", ".tex", ".rst", ".html", ".htm"];
const UNREADABLE = "Rumi reads PDF, Word (.docx), PowerPoint (.pptx), OpenDocument, text, Markdown, LaTeX and HTML files.";
// Uploads are "file"; "pdf" and "linkedin" (a LinkedIn PDF) are from before, and still listed.
const FILE_KINDS = ["file", "pdf", "linkedin"];
// The kinds the API replaces when the same account is added again (sources.replace).
const REPLACED = ["scholar", "github", "notion", "slack"];

// The accounts and notes. "connect": through the provider's sign-in, if the API has its app.
const ACCOUNTS = [
  { kind: "github", name: "GitHub", connect: true, about: "Pick repositories, private ones too. Rumi reads their READMEs and docs." },
  { kind: "scholar", name: "Semantic Scholar", about: "Find yourself by name. Rumi reads your papers’ titles and abstracts." },
  { kind: "notion", name: "Notion", connect: true, about: "Pick pages on Notion. Rumi reads their text." },
  { kind: "slack", name: "Slack", connect: true, about: "Pick channels. Rumi reads only your own messages in them." },
  { kind: "obsidian", name: "Obsidian", about: "Choose your vault’s folder. Rumi reads its Markdown notes." },
];

// What a connection that just came back says (lib/connect.js, ?connect=…&result=…). "declined":
// the user said no on the provider's page, which needs no message.
function outcomeNotice({ provider, result }) {
  const name = ACCOUNTS.find((a) => a.kind === provider)?.name ?? provider;
  const messages = {
    added: { title: `${name} added.` },
    expired: { error: true, title: `That took too long. Connect ${name} again.` },
    empty: { error: true, title: `Nothing was shared. Connect ${name} again and pick at least one page.` },
    failed: { error: true, title: `Rumi couldn’t read your ${name}. Try again in a minute.` },
    full: { error: true, title: `Remove a source, then connect ${name} again.` },
  };
  return Object.hasOwn(messages, result) ? messages[result] : null;
}

// A folder's Markdown notes as one text, newest first, up to what the API keeps. Hidden folders
// (.obsidian's settings, .trash) are left out.
async function readNotes(files) {
  const notes = files
    .filter((f) => /\.(md|markdown)$/i.test(f.name) && !f.webkitRelativePath.split("/").some((part) => part.startsWith(".")))
    .sort((a, b) => b.lastModified - a.lastModified);
  let text = "";
  let count = 0;
  for (const note of notes) {
    if (text.length >= NOTES_CHARS) {
      break;
    }
    text += `# ${note.name.replace(/\.(md|markdown)$/i, "")}\n${await note.text()}\n\n`;
    count += 1;
  }
  const folder = files[0]?.webkitRelativePath.split("/")[0] || "Notes";
  return { title: folder, text: text.slice(0, NOTES_CHARS), count };
}

export default function SourcesEditor({ initial, connect, mode }) {
  const [sources, setSources] = useState(initial.sources);
  const [pending, setPending] = useState([]); // files being read, or that failed: { key, title, error }
  const [error, setError] = useState(null); // { message, signIn }
  const [description, setDescription] = useState(initial.description);
  const [savedDescription, setSavedDescription] = useState(initial.description);
  const [descriptionNote, setDescriptionNote] = useState(null);
  // Kept from the first render: the address loses ?connect=… right after (below).
  const [outcome] = useState(() => connect.outcome && outcomeNotice(connect.outcome));
  const [slack, setSlack] = useState(connect.slack);
  const [continuing, startContinue] = useTransition();
  const pathname = usePathname();
  const router = useRouter();

  // Back from a provider: the outcome is shown once, and a reload doesn't show it again.
  useEffect(() => {
    if (connect.outcome) {
      router.replace(pathname, { scroll: false });
    }
  }, [connect.outcome, pathname, router]);

  const full = sources.length + pending.filter((p) => !p.error).length >= initial.limit;

  // An API answer that failed: the message, and whether signing in again would fix it.
  function failed(result) {
    setError({ message: result.error, signIn: result.signIn });
  }

  function added(result) {
    const { data } = result;
    if (data) {
      // An account added again replaces what was read from it (same kind, and its id in the url);
      // a link or notes are added as well.
      const replaces = (s) => REPLACED.includes(data.kind) && s.kind === data.kind && s.url === data.url;
      setSources((rows) => [...rows.filter((s) => !replaces(s)), data]);
    }
    return result;
  }

  // Send one document to the upload route; returns { data } (the new source) or { error }.
  async function uploadOne(file) {
    if (!FILE_TYPES.some((type) => file.name.toLowerCase().endsWith(type))) {
      return { error: UNREADABLE };
    }
    if (file.size > MAX_FILE_BYTES) {
      return { error: "This file is over 20 MB." };
    }
    let res;
    try {
      res = await fetch("/welcome/upload", {
        method: "POST",
        body: file,
        headers: { "X-File-Name": encodeURIComponent(file.name) },
      });
    } catch {
      return { error: "The upload stopped. Check your connection and try again." };
    }
    const data = await res.json().catch(() => ({}));
    if (res.ok) {
      setSources((rows) => [...rows, data]);
      return { data };
    }
    if (res.status === 401) {
      failed({ error: "Your sign-in has expired. Sign in again to continue.", signIn: true });
      return {};
    }
    return { error: typeof data.detail === "string" ? data.detail : "Rumi couldn't read this file." };
  }

  // Dropped or chosen documents, one after the other, each shown as "Reading…" until it's read.
  async function upload(files) {
    setError(null);
    for (const file of files) {
      const key = `${file.name}-${file.lastModified}-${Math.random()}`;
      setPending((rows) => [...rows, { key, title: file.name }]);
      const result = await uploadOne(file);
      setPending((rows) =>
        result.error ? rows.map((r) => (r.key === key ? { ...r, error: result.error } : r)) : rows.filter((r) => r.key !== key),
      );
    }
  }

  async function addFolder(files) {
    setError(null);
    const notes = await readNotes(files);
    if (!notes.count) {
      return { error: "This folder has no Markdown notes." };
    }
    return added(await addNotes(notes.title, notes.text, notes.count));
  }

  async function remove(id) {
    const result = await removeSource(id);
    if (result.error) {
      failed(result);
      return false;
    }
    setSources(result.data.sources);
    return true;
  }

  async function saveWords() {
    setDescriptionNote(null);
    const result = await saveDescription(description.trim());
    if (result.error) {
      failed(result);
      return;
    }
    setSavedDescription(result.data.description);
    setDescription(result.data.description);
    setDescriptionNote("Saved.");
  }

  // Continue: save the description if it changed, then open step 2. Saving it first, then
  // navigating, so step 2 renders once, with suggestions made from it.
  function next() {
    setError(null);
    startContinue(async () => {
      if (description.trim() !== savedDescription) {
        const result = await saveDescription(description.trim());
        if (result.error) {
          failed(result);
          return;
        }
      }
      router.push("/welcome/topics");
    });
  }

  const ofKind = (kinds) => sources.filter((s) => kinds.includes(s.kind));
  const rows = (list) =>
    list.map((s) => <SourceRow key={s.id} title={s.title} detail={s.detail} onRemove={() => remove(s.id)} />);
  const accounts = ACCOUNTS.filter((a) => !a.connect || connect.providers.includes(a.kind) || ofKind([a.kind]).length);

  return (
    <div className="flex flex-col gap-10">
      {error && (
        <Notice tone="error" title={error.message} action={error.signIn && <Button href={`/signin?next=${encodeURIComponent(pathname)}`} size="sm">Sign in again</Button>} />
      )}
      {outcome && <Notice tone={outcome.error ? "error" : "info"} title={outcome.title} />}
      {full && (
        <Notice title={`You have ${initial.limit} sources, the most Rumi keeps.`}>Remove one to add another.</Notice>
      )}

      <section aria-labelledby="files" className="flex flex-col gap-3">
        <h2 id="files" className="text-title font-semibold">Your documents</h2>
        <DropZone onFiles={(files) => upload(files)} disabled={full} />
        {(ofKind(FILE_KINDS).length > 0 || pending.length > 0) && (
          <ul className="flex flex-col gap-2" aria-label="Your documents">
            {rows(ofKind(FILE_KINDS))}
            {pending.map((p) => (
              <SourceRow
                key={p.key}
                title={p.title}
                status={p.error ? "error" : "reading"}
                error={p.error}
                onDismiss={() => setPending((list) => list.filter((r) => r.key !== p.key))}
              />
            ))}
          </ul>
        )}
      </section>

      <section aria-labelledby="accounts" className="flex flex-col gap-3">
        <h2 id="accounts" className="text-title font-semibold">Your accounts and notes</h2>
        <div className="grid gap-3 sm:grid-cols-2">
          {accounts.map((account) => (
            <AccountTile
              key={account.kind}
              account={account}
              added={ofKind([account.kind])}
              disabled={full}
              mode={mode}
              canConnect={connect.providers.includes(account.kind)}
              onRemove={remove}
            >
              {account.kind === "scholar" && <ScholarSearch disabled={full} onPick={async (id) => added(await addScholar(id))} />}
              {account.kind === "obsidian" && !ofKind(["obsidian"]).length && <FolderButton disabled={full} onFolder={addFolder} />}
              {account.kind === "slack" && slack && (
                <SlackPicker
                  slack={slack}
                  onImport={async (ids) => {
                    const result = added(await importSlack(ids));
                    setSlack(result.error ? { error: result.error } : null);
                    return result;
                  }}
                  onCancel={() => {
                    setSlack(null);
                    cancelSlack();
                  }}
                />
              )}
            </AccountTile>
          ))}
        </div>
        <LinkForm onAdd={async (url) => added(await addLink(url))} disabled={full} />
        {ofKind(["link"]).length > 0 && (
          <ul className="flex flex-col gap-2" aria-label="Your pages">{rows(ofKind(["link"]))}</ul>
        )}
      </section>

      <section className="flex flex-col gap-3">
        <Field
          label="In your own words"
          hint="What you work on, and what you'd like to follow."
          multiline
          rows={4}
          maxLength={DESCRIPTION_MAX}
          value={description}
          onChange={(e) => {
            setDescription(e.target.value);
            setDescriptionNote(null);
          }}
          placeholder="For example: I fine-tune small embedding models to recommend papers, and I'd like to follow RL for reasoning."
        />
        <div className="flex flex-wrap items-center justify-between gap-3 text-meta text-grey">
          <span>{description.length.toLocaleString("en")} of 1,000 characters</span>
          {mode === "account" && (
            <span className="flex items-center gap-3">
              {descriptionNote && <span role="status">{descriptionNote}</span>}
              <Button size="sm" onClick={saveWords} disabled={description.trim() === savedDescription}>Save</Button>
            </span>
          )}
        </div>
      </section>

      {mode === "welcome" && (
        <div className="flex items-center justify-end gap-5 border-t border-line pt-6">
          <Button variant="primary" onClick={next} disabled={continuing || pending.some((p) => !p.error)}>
            {continuing ? "Reading your work…" : "Continue"}
          </Button>
        </div>
      )}
    </div>
  );
}

// The drop zone: drop documents on it, or choose them with the button.
function DropZone({ onFiles, disabled }) {
  const input = useRef(null);
  const [over, setOver] = useState(false);
  return (
    <div
      onDragOver={(e) => {
        e.preventDefault();
        setOver(!disabled);
      }}
      onDragLeave={() => setOver(false)}
      onDrop={(e) => {
        e.preventDefault();
        setOver(false);
        if (!disabled) {
          onFiles([...e.dataTransfer.files]);
        }
      }}
      className={`flex flex-wrap items-center justify-between gap-4 rounded-lg border border-dashed bg-raised p-7 ${over ? "border-ink" : "border-edge"}`}
    >
      <div className="flex items-center gap-3.5">
        <Icon name="upload" size={28} className="text-grey" />
        <div>
          <p>Drop documents here</p>
          <p className="text-meta text-grey">Up to 20 MB each.</p>
        </div>
      </div>
      <input
        ref={input}
        type="file"
        accept={FILE_TYPES.join(",")}
        multiple
        hidden
        onChange={(e) => {
          onFiles([...e.target.files]);
          e.target.value = ""; // the same file can be chosen again
        }}
      />
      <Button onClick={() => input.current?.click()} disabled={disabled}>Choose files</Button>
    </div>
  );
}

// One account or notes app: what it reads, what was added from it (with Remove), and how to add
// it: Connect (a link to app/connect/, which leaves for the provider's sign-in) or, as children,
// Semantic Scholar's search, Obsidian's folder button and Slack's channel picker.
function AccountTile({ account, added, disabled, mode, canConnect, onRemove, children }) {
  const connected = added.length > 0;
  return (
    <div className={`flex flex-col gap-3 rounded-lg border p-4 ${connected ? "border-edge bg-raised" : "border-line"}`}>
      <div className="flex items-center gap-3.5">
        <span aria-hidden="true" className="grid size-9 shrink-0 place-items-center rounded-lg bg-line font-semibold">
          <ProviderLogo kind={account.kind} />
        </span>
        <div className="min-w-0 flex-1">
          <h3 className="font-semibold">{account.name}</h3>
          <p className="text-meta text-grey">{account.about}</p>
        </div>
        {/* A plain link, not next/link: prefetching it would start a sign-in. */}
        {canConnect && !(disabled && !connected) && (
          <a href={`/connect/${account.kind}?from=${mode}`} className={buttonClasses({ size: "sm" })}>
            {connected ? "Update" : "Connect"}
          </a>
        )}
      </div>
      {connected && (
        <ul className="flex flex-col gap-2" aria-label={`Your ${account.name}`}>
          {added.map((s) => (
            <SourceRow key={s.id} title={s.title} detail={s.detail} onRemove={() => onRemove(s.id)} />
          ))}
        </ul>
      )}
      {connected && account.kind === "github" && (
        <p className="text-meta text-grey">
          To pick other repositories, change them in{" "}
          <a href="https://github.com/settings/installations" className="underline hover:text-ink">GitHub’s settings</a>, then Update.
        </p>
      )}
      {children}
    </div>
  );
}

// Obsidian: choose the vault's folder; its notes are read in the browser (readNotes).
function FolderButton({ disabled, onFolder }) {
  const input = useRef(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState(null);
  return (
    <>
      <input
        ref={input}
        type="file"
        hidden
        webkitdirectory=""
        onChange={async (e) => {
          const files = [...e.target.files];
          e.target.value = "";
          if (files.length) {
            setBusy(true);
            setError(null);
            const result = await onFolder(files);
            setBusy(false);
            setError(result?.error ?? null);
          }
        }}
      />
      <Button size="sm" className="self-start" onClick={() => input.current?.click()} disabled={disabled || busy}>
        {busy ? <><Spinner /> Reading…</> : "Choose a folder"}
      </Button>
      {error && <p role="alert" className="text-meta text-red">{error}</p>}
    </>
  );
}

// Semantic Scholar: search a name (or paste an author page's link), then pick yourself among the
// matches; your papers are read then.
function ScholarSearch({ disabled, onPick }) {
  const [query, setQuery] = useState("");
  const [matches, setMatches] = useState(null);
  const [busy, setBusy] = useState(null); // "search", or the id of the author being read
  const [error, setError] = useState(null);

  async function search(e) {
    e.preventDefault();
    if (!query.trim()) {
      return;
    }
    setBusy("search");
    setError(null);
    const result = await searchScholar(query.trim());
    setBusy(null);
    setMatches(result.data ?? null);
    setError(result.error ?? (result.data?.length ? null : "No author by that name. Try another spelling, or paste your author page’s link."));
  }

  async function pick(id) {
    setBusy(id);
    setError(null);
    const result = await onPick(id);
    setBusy(null);
    if (result.error) {
      setError(result.error);
    } else {
      setMatches(null);
      setQuery("");
    }
  }

  return (
    <div className="flex flex-col gap-3">
      <form className="flex flex-wrap items-end gap-2" onSubmit={search}>
        <Field
          className="min-w-0 flex-1 basis-48"
          label="Your name or author page"
          placeholder="Ada Lovelace"
          value={query}
          onChange={(e) => setQuery(e.target.value)}
          required
          autoComplete="name"
          spellCheck={false}
          disabled={disabled}
        />
        <Button type="submit" disabled={disabled || busy !== null}>
          {busy === "search" ? <><Spinner /> Searching…</> : "Search"}
        </Button>
      </form>
      {matches?.length > 0 && (
        <ul className="flex flex-col gap-2" aria-label="Authors found">
          {matches.map((author) => (
            <li key={author.id} className="flex flex-wrap items-center justify-between gap-x-3 gap-y-2 rounded-lg border border-line px-4 py-3">
              <div className="min-w-0 flex-1">
                <p className="truncate font-semibold">{author.name}</p>
                <p className="text-meta text-grey">
                  {[author.affiliations[0], `${author.papers.toLocaleString("en")} paper${author.papers === 1 ? "" : "s"}`, `h-index ${author.h_index}`].filter(Boolean).join(" · ")}
                </p>
              </div>
              <Button size="sm" onClick={() => pick(author.id)} disabled={busy !== null} aria-label={`This is me: ${author.name}`}>
                {busy === author.id ? <><Spinner /> Reading…</> : "This is me"}
              </Button>
            </li>
          ))}
        </ul>
      )}
      {error && <p role="alert" className="text-meta text-red">{error}</p>}
    </div>
  );
}

// Slack, back from its sign-in: the user's channels, to pick up to SLACK_CHANNELS. Their own
// messages in those are read, then the token is revoked; Cancel revokes it at once.
function SlackPicker({ slack, onImport, onCancel }) {
  const [picked, setPicked] = useState([]);
  const [busy, setBusy] = useState(false);
  const legend = useRef(null);

  useEffect(() => {
    legend.current?.scrollIntoView({ block: "center" }); // the page opened at its top
    legend.current?.focus();
  }, []);

  if (slack.error) {
    return <p role="alert" className="text-meta text-red">{slack.error}</p>;
  }
  const toggle = (id) => setPicked((list) => (list.includes(id) ? list.filter((i) => i !== id) : [...list, id]));
  return (
    <form
      className="flex flex-col gap-3"
      onSubmit={async (e) => {
        e.preventDefault();
        setBusy(true);
        await onImport(picked);
        setBusy(false);
      }}
    >
      <fieldset className="flex flex-col gap-2">
        <legend ref={legend} tabIndex={-1} className="mb-2 text-body font-semibold">
          Pick up to {SLACK_CHANNELS} channels
        </legend>
        {slack.channels.length === 0 && <p className="text-meta text-grey">You aren’t in any channel.</p>}
        <div className="flex max-h-64 empty:hidden flex-col gap-1 overflow-y-auto rounded-md border border-line p-2">
          {slack.channels.map((channel) => (
            <label key={channel.id} className="flex items-center gap-2.5 rounded px-2 py-1.5 hover:bg-line">
              <input
                type="checkbox"
                checked={picked.includes(channel.id)}
                onChange={() => toggle(channel.id)}
                disabled={!picked.includes(channel.id) && picked.length >= SLACK_CHANNELS}
                className="size-4 accent-blue"
              />
              <span className="min-w-0 truncate">#{channel.name}</span>
              {channel.private && <span className="text-meta text-grey">private</span>}
            </label>
          ))}
        </div>
      </fieldset>
      <div className="flex flex-wrap items-center gap-3">
        <Button type="submit" size="sm" disabled={busy || picked.length === 0}>
          {busy ? <><Spinner /> Reading…</> : "Read my messages"}
        </Button>
        <Button variant="quiet" onClick={onCancel} disabled={busy}>Cancel</Button>
      </div>
    </form>
  );
}

// Any other page, by its link: a website, a lab page, a blog post, a document online.
function LinkForm({ onAdd, disabled }) {
  const [url, setUrl] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState(null);
  return (
    <form
      className="flex flex-col gap-2"
      onSubmit={async (e) => {
        e.preventDefault();
        if (!url.trim()) {
          return;
        }
        setBusy(true);
        setError(null);
        const result = await onAdd(url.trim());
        setBusy(false);
        if (result.error) {
          setError(result.error);
        } else {
          setUrl("");
        }
      }}
    >
      <div className="flex flex-wrap items-end gap-2">
        <Field
          className="min-w-0 flex-1 basis-72"
          label="Any other page"
          inputMode="url"
          autoComplete="url"
          spellCheck={false}
          placeholder="https://"
          value={url}
          onChange={(e) => setUrl(e.target.value)}
          disabled={disabled}
          aria-invalid={Boolean(error)}
          aria-describedby={error ? "link-error" : undefined}
        />
        <Button type="submit" disabled={disabled || busy}>
          {busy ? <><Spinner /> Reading…</> : "Add"}
        </Button>
      </div>
      {error && <p id="link-error" role="alert" className="text-meta text-red">{error}</p>}
    </form>
  );
}
