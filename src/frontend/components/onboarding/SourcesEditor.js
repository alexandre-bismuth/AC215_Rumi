// What the user shares about their work: PDFs, accounts, notes, any page, and a description in
// their own words. Step 1 of onboarding ("welcome"), and the account's sources page ("account").
// Each source is read and saved as soon as it's added; the description is saved by Continue in
// onboarding, or by its own Save button on the account page.
// "use client": files are picked and dropped, and the list changes, in the browser.
"use client";

import { usePathname, useRouter } from "next/navigation";
import { useRef, useState, useTransition } from "react";
import { addNotes, addSource, removeSource, saveDescription } from "@/app/welcome/actions";
import { Button, Field, Icon, Notice } from "@/components/ui";
import SourceRow, { Spinner } from "./SourceRow";

const MAX_PDF_BYTES = 20 * 1024 * 1024; // as the API (connectors.MAX_PDF_BYTES)
const NOTES_CHARS = 100_000; // what the API keeps of a source
const DESCRIPTION_MAX = 1000;

// The accounts and notes, in the mockup's order. Notion and Slack need apps of their own (OAuth):
// shown as coming, with nothing to click.
const ACCOUNTS = [
  { kind: "github", name: "GitHub", badge: "G", about: "Your public repositories.", form: { label: "GitHub username", placeholder: "octocat" } },
  { kind: "linkedin", name: "LinkedIn", badge: "in", about: "Your profile as a PDF: on LinkedIn, open your profile, then More, then Save to PDF." },
  { kind: "scholar", name: "Semantic Scholar", badge: "S", about: "Your papers, from your author page.", form: { label: "Author page link", placeholder: "https://www.semanticscholar.org/author/…" } },
  { kind: "obsidian", name: "Obsidian", badge: "O", about: "A folder of notes. Only the text of its Markdown files is sent." },
  { kind: "notion", name: "Notion", badge: "N", about: "Only the pages you pick.", soon: true },
  { kind: "slack", name: "Slack", badge: "#", about: "Only the channels you pick.", soon: true },
];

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

export default function SourcesEditor({ initial, mode }) {
  const [sources, setSources] = useState(initial.sources);
  const [pending, setPending] = useState([]); // files being read, or that failed: { key, title, error }
  const [error, setError] = useState(null); // { message, signIn }
  const [description, setDescription] = useState(initial.description);
  const [savedDescription, setSavedDescription] = useState(initial.description);
  const [descriptionNote, setDescriptionNote] = useState(null);
  const [continuing, startContinue] = useTransition();
  const pathname = usePathname();
  const router = useRouter();

  const full = sources.length + pending.filter((p) => !p.error).length >= initial.limit;

  // An API answer that failed: the message, and whether signing in again would fix it.
  function failed(result) {
    setError({ message: result.error, signIn: result.signIn });
  }

  // Send one PDF to the upload route; returns { data } (the new source) or { error }.
  async function uploadOne(file, kind) {
    if (!/\.pdf$/i.test(file.name) && file.type !== "application/pdf") {
      return { error: "Only PDFs can be added here." };
    }
    if (file.size > MAX_PDF_BYTES) {
      return { error: "This file is over 20 MB." };
    }
    let res;
    try {
      res = await fetch(`/welcome/upload?kind=${kind}`, {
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

  // Dropped or chosen PDFs, one after the other, each shown as "Reading…" until it's read.
  async function upload(files) {
    setError(null);
    for (const file of files) {
      const key = `${file.name}-${file.lastModified}-${Math.random()}`;
      setPending((rows) => [...rows, { key, title: file.name }]);
      const result = await uploadOne(file, "pdf");
      setPending((rows) =>
        result.error ? rows.map((r) => (r.key === key ? { ...r, error: result.error } : r)) : rows.filter((r) => r.key !== key),
      );
    }
  }

  async function connect(kind, value) {
    setError(null);
    const result = await addSource(kind, value);
    if (result.data) {
      setSources((rows) => [...rows, result.data]);
    }
    return result;
  }

  async function addFolder(files) {
    setError(null);
    const notes = await readNotes(files);
    if (!notes.count) {
      return { error: "This folder has no Markdown notes." };
    }
    const result = await addNotes(notes.title, notes.text, notes.count);
    if (result.data) {
      setSources((rows) => [...rows, result.data]);
    }
    return result;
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

  return (
    <div className="flex flex-col gap-10">
      {error && (
        <Notice tone="error" title={error.message} action={error.signIn && <Button href={`/signin?next=${encodeURIComponent(pathname)}`} size="sm">Sign in again</Button>} />
      )}
      {full && (
        <Notice title={`You have ${initial.limit} sources, the most Rumi keeps.`}>Remove one to add another.</Notice>
      )}

      <section aria-labelledby="files" className="flex flex-col gap-3">
        <h2 id="files" className="text-title font-semibold">A resume, a paper, any PDF</h2>
        <DropZone onFiles={(files) => upload(files)} disabled={full} />
        {(ofKind(["pdf"]).length > 0 || pending.length > 0) && (
          <ul className="flex flex-col gap-2" aria-label="Your files">
            {rows(ofKind(["pdf"]))}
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
          {ACCOUNTS.map((account) => (
            <AccountTile
              key={account.kind}
              account={account}
              added={ofKind([account.kind])}
              disabled={full}
              onConnect={(value) => connect(account.kind, value)}
              onUpload={(files) => uploadOne(files[0], "linkedin")}
              onFolder={addFolder}
              onRemove={remove}
            />
          ))}
        </div>
        <LinkForm onAdd={(url) => connect("link", url)} disabled={full} />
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

      <p className="text-meta text-grey">
        Rumi reads these to suggest topics, rank your papers and answer your questions. Only their text is kept, never
        shared, and you can remove any of it here at any time.
      </p>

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

// The PDF drop zone: drop files on it, or choose them with the button.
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
          <p>Drop PDFs here</p>
          <p className="text-meta text-grey">Up to 20 MB each. Only their text is kept.</p>
        </div>
      </div>
      <input
        ref={input}
        type="file"
        accept="application/pdf,.pdf"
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

// One account or notes app: what it reads, then either what was added (with Remove) or how to add
// it: a short form (GitHub, Semantic Scholar), a PDF (LinkedIn) or a folder (Obsidian).
function AccountTile({ account, added, disabled, onConnect, onUpload, onFolder, onRemove }) {
  const [open, setOpen] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState(null);
  const [value, setValue] = useState("");
  const file = useRef(null);
  const field = useRef(null);
  const connected = added.length > 0;

  async function run(work) {
    setBusy(true);
    setError(null);
    const result = await work();
    setBusy(false);
    if (result?.error) {
      setError(result.error);
    } else {
      setOpen(false);
      setValue("");
    }
  }

  let action = null;
  if (account.soon) {
    action = <span className="text-meta text-grey">Soon</span>;
  } else if (!connected && account.form) {
    action = (
      <Button
        size="sm"
        aria-expanded={open}
        onClick={() => {
          setOpen(!open);
          setTimeout(() => field.current?.focus());
        }}
        disabled={disabled}
      >
        {open ? "Cancel" : "Add"}
      </Button>
    );
  } else if (!connected) {
    const folder = account.kind === "obsidian";
    action = (
      <>
        <input
          ref={file}
          type="file"
          hidden
          {...(folder ? { webkitdirectory: "" } : { accept: "application/pdf,.pdf" })}
          onChange={(e) => {
            const files = [...e.target.files];
            e.target.value = "";
            if (files.length) {
              run(() => (folder ? onFolder(files) : onUpload(files)));
            }
          }}
        />
        <Button size="sm" onClick={() => file.current?.click()} disabled={disabled || busy}>
          {busy ? "Reading…" : folder ? "Choose a folder" : "Upload"}
        </Button>
      </>
    );
  }

  return (
    <div className={`flex flex-col gap-3 rounded-lg border p-4 ${connected ? "border-edge bg-raised" : "border-line"}`}>
      <div className="flex items-center gap-3.5">
        <span aria-hidden="true" className="grid size-9 shrink-0 place-items-center rounded-lg bg-line font-semibold">
          {account.badge}
        </span>
        <div className="min-w-0 flex-1">
          <h3 className="font-semibold">{account.name}</h3>
          <p className="text-meta text-grey">{connected ? "Added. Rumi has read it." : account.about}</p>
        </div>
        {action}
      </div>
      {connected && (
        <ul className="flex flex-col gap-2" aria-label={`Your ${account.name}`}>
          {added.map((s) => (
            <SourceRow key={s.id} title={s.title} detail={s.detail} onRemove={() => onRemove(s.id)} />
          ))}
        </ul>
      )}
      {open && account.form && (
        <form
          className="flex flex-wrap items-end gap-2"
          onSubmit={(e) => {
            e.preventDefault();
            if (value.trim()) {
              run(() => onConnect(value.trim()));
            }
          }}
        >
          <Field
            ref={field}
            className="min-w-0 flex-1 basis-48"
            label={account.form.label}
            placeholder={account.form.placeholder}
            value={value}
            onChange={(e) => setValue(e.target.value)}
            required
            autoComplete="off"
            spellCheck={false}
          />
          <Button type="submit" disabled={busy}>
            {busy ? <><Spinner /> Reading…</> : "Add"}
          </Button>
        </form>
      )}
      {error && <p role="alert" className="text-meta text-red">{error}</p>}
    </div>
  );
}

// Any other page: a website, a lab page, a blog, or a PDF's link.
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
          label="Any other page: a website, a lab page, a blog"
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
