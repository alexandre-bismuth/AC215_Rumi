// URL: /privacy — what Rumi keeps, who processes it, and how to delete it. Public. Keep it true:
// a new table or a new service that receives user data changes this page.
import Link from "next/link";
import Prose, { Part } from "@/components/legal/Prose";

export const metadata = {
  title: "Privacy",
  description: "What Rumi keeps about you, who processes it, and how to delete it.",
};

export default function PrivacyPage() {
  return (
    <Prose title="Privacy" lead="Rumi is a student project. It keeps what it needs to pick papers for you, and nothing for anyone else. Last updated 26 November 2026.">
      <Part title="What Rumi keeps">
        <ul>
          <li><strong>Your account:</strong> your email address, and the account number Firebase gives your sign-in. Never a password: Google or GitHub checks it.</li>
          <li><strong>Your research:</strong> the description you write, the topics you follow, and the text of the sources you add (below), never the files themselves.</li>
          <li><strong>What you do in Rumi:</strong> the papers you save, “More like this” and “Less like this”, and your chats about papers.</li>
          <li><strong>Gemini features:</strong> whether you asked for them and our answer, and what each Gemini call cost (its token counts and price, never its text).</li>
          <li><strong>Your settings:</strong> the weekly email (on or off, the day, the time) and your time zone.</li>
        </ul>
        <p>Rumi has no ads, no analytics and no trackers, and sells nothing.</p>
      </Part>

      <Part title="What Rumi reads from your sources">
        <ul>
          <li><strong>Documents</strong> you upload: their text.</li>
          <li><strong>GitHub:</strong> the repositories you pick when you install Rumi’s GitHub app, private ones included: their names, descriptions, READMEs and a few files from their docs. The app can only read them.</li>
          <li><strong>Semantic Scholar:</strong> the author you pick as yourself: the titles and abstracts of your newest papers.</li>
          <li><strong>Notion:</strong> the text of the pages you pick on Notion’s own screen.</li>
          <li><strong>Slack:</strong> your own messages in the channels you pick. Never other people’s messages, nor your direct messages.</li>
          <li><strong>Obsidian:</strong> the text of the Markdown notes in the folder you choose. Your browser reads them; other files never leave it.</li>
          <li><strong>Links:</strong> the text of the public page.</li>
        </ul>
        <p>
          Rumi reads GitHub, Notion and Slack once, while you connect them, then gives back its
          access: it keeps no password or access token. To update one, connect it again. The
          GitHub app stays installed until you remove it in GitHub’s settings, but Rumi can’t use
          it without you.
        </p>
      </Part>

      <Part title="How it is used">
        <ul>
          <li>To rank each day’s papers for you, and to say why each one is there.</li>
          <li>To answer your questions in a paper’s chat.</li>
          <li>
            To run the Gemini features, which are invite only during the beta. We approve each
            request by hand, seeing your email address and how you signed in. They are free for
            you: an approved account gets $10 of Gemini, which we pay for, and they turn off once
            it is used.
          </li>
          <li>To send you the weekly email, only if you turn it on. Rumi doesn’t send it yet.</li>
        </ul>
        <p>
          Only you see your data in the app. The students who run Rumi can reach the database to
          keep it working. Visitors who aren’t signed in see a fixed example made from public arXiv
          papers, never anyone’s data.
        </p>
      </Part>

      <Part title="Who processes it">
        <ul>
          <li><strong>Google Cloud</strong> runs Rumi and its database, in the United States.</li>
          <li><strong>Firebase Authentication</strong> (Google) handles sign-in. It keeps what Google or GitHub shares with it: your email address, name and profile photo. Rumi uses only the email address.</li>
          <li>
            <strong>Gemini</strong> (Google Cloud’s Vertex AI) writes summaries and answers chats.
            To answer you, it receives the paper, your question and, when you ask about your own
            research, your description, topics and sources. Under Google Cloud’s terms, Google
            doesn’t use them to train its models; it may keep them up to 24 hours to answer faster,
            and log them to detect abuse.
          </li>
        </ul>
        <p>
          Rumi’s own logs record errors and how much each Gemini call used, never your description,
          sources or chats. Google Cloud also logs each page request: its address, which includes
          what you search for, and the IP address it came from.
        </p>
      </Part>

      <Part title="Cookies">
        <p>
          One cookie keeps you signed in. Firebase also keeps your sign-in in this browser’s
          storage. While you connect GitHub, Notion or Slack, two more last a few minutes: the page
          to come back to and, for Slack, its access sealed until you pick channels. Nothing else
          is stored, and nothing tracks you across sites.
        </p>
      </Part>

      <Part title="Deleting your data">
        <p>
          In your <Link href="/account">account</Link>, “Delete my data” deletes all of the above at
          once. It can’t be undone. Once Google or GitHub confirms it’s you, it also deletes your
          sign-in at Firebase; if that step fails, sign in again and delete once more. Until then,
          Rumi keeps your data for as long as you have an account. One thing stays: if you had asked
          for the Gemini features, our answer and the dollars you had used, under a one-way code made
          from your account number, with no email. So the same sign-in can’t get a second $10.
        </p>
      </Part>

      <Part title="Questions">
        <p>
          Rumi is made by students in Harvard’s AC215 course. Its code is public on{" "}
          <a href="https://github.com/alexandre-bismuth/AC215_Rumi">GitHub</a>, where you can
          ask about this page. Please don’t put personal details there.
        </p>
      </Part>
    </Prose>
  );
}
