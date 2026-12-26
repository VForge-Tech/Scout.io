# Scout.io user manual

How to put a Scout.io chatbot on your website. It takes a chatbot, something for it to
answer from, and a few lines of HTML.

The pictures were taken on 2026-12-26 with invented shops: the forms with a bookshop
([examples/website](examples/website/index.html)), the chats with the outdoor shop of the
[public demo](https://vforge-tech.github.io/Scout.io/). The answers in them come from a real
model. You can ask that chatbot yourself on the
[sample shop](https://vforge-tech.github.io/Scout.io/sample-shop/); if nobody used it for a
while, the first answer can take up to two minutes.

**Contents:** [Before you start](#before-you-start) ·
[1 Account](#1-create-an-account) · [2 Chatbot](#2-create-a-chatbot) ·
[3 Knowledge](#3-give-it-something-to-answer-from) · [4 Try it](#4-try-it) ·
[5 Copy the code](#5-copy-the-code) · [6 Put it on your site](#6-put-it-on-your-site) ·
[Options](#options) · [Your customers' data](#your-customers-data) ·
[Problems](#when-something-does-not-work)

## Before you start

You need the address of a running Scout.io server.

**The public server is only a demo.** At <https://vforge-tech.github.io/Scout.io/> you can
look around and chat with the sample chatbots, but not sign up or add your own. For your own
chatbot you need your own server:

- on your computer: [local development](docs/getting-started/local-development.md)
- on the internet: [demo deployment](docs/getting-started/demo-deployment.md)

A server on your computer is enough to try everything here. Visitors can only use the chat
when the server has a public `https://` address.

## 1. Create an account

Open the dashboard's sign-in page, choose **Create an account** and fill in the form. The organization is your
company; chatbots and documents belong to it.

![Sign-up form with name, organization, email and password](docs/images/manual/01-sign-up.png)

If it says "New accounts are not open on this server", ask whoever runs the server for an account.

## 2. Create a chatbot

Open **Chatbots**, then **Create chatbot**. Give it a name and choose a model tier. **Balanced**
suits most sites; you can change it later.

![Form for a new chatbot with three model tiers](docs/images/manual/02-new-chatbot.png)

## 3. Give it something to answer from

The chatbot answers from its knowledge sources. On its page, choose **Add source** and a type:

| Type | What to give |
|---|---|
| Website | The address of one public page. Links on it are not followed |
| PDF, Markdown, Word, text file | A file of up to 10 MB. Scanned pages without text cannot be read |
| Pasted text | The text itself |
| SQL database, External API, Git repository | See the [client guide](docs/guides/client-guide.md#knowledge-sources-dashboardknowledge-sources) |

![Dialog for adding a Markdown file](docs/images/manual/03-add-source.png)

Wait until the source says **Synced**. If it says **Failed**, the page
**Knowledge Sources** shows the reason. An uploaded file is listed under its place on the server, not
under its own name.

![A source marked as synced](docs/images/manual/04-synced.png)

Good sources are short and factual: delivery times, returns, opening hours, prices. Do not add
anything a visitor must not read.

To keep passages with certain words out of the answers, add a policy under **Policies**:

![A policy that blocks two terms](docs/images/manual/11-policy.png)

## 4. Try it

Open **Playground**, choose the chatbot and ask what your visitors will ask. If an answer is
missing, add it to a source and ask again.

![A question and its answer in the playground](docs/images/manual/05-playground.png)

## 5. Copy the code

Open **Developer**, then **Widget Integration**. Choose the chatbot and choose **Copy**.

![Embed code for the chosen chatbot](docs/images/manual/06-embed-code.png)

## 6. Put it on your site

Paste the code just before `</body>`, on every page that should have the chat:

```html
<!-- Scout.io Chat Widget -->
<script src="https://vforge-tech.github.io/Scout.io/widget/v1/scout-widget.js" defer></script>
<script>
  window.addEventListener('load', function() {
    ScoutWidget.init({
      chatbotId: 'YOUR_CHATBOT_ID',
      apiUrl: 'https://YOUR-SCOUT-SERVER',
      theme: 'light'
    });
  });
</script>
```

The code from the dashboard already has your chatbot and server in it. Check `apiUrl`: on a
published site it must start with `https://` and must not be `localhost`.

Reload the page. A round button is in the corner:

![The shop with the chat button in the corner](docs/images/manual/07-site.png)

Choose it and ask a question:

![The open chat on the shop's page](docs/images/manual/08-site-chat.png)

It also fits a phone:

<img src="docs/images/manual/09-phone.png" alt="The chat on a phone" width="300">

The chat does not touch your page's design, and your page's styles do not reach into it; only
your font is used.

### Site builders

Use the place for custom HTML or footer code, often called "custom code", "footer scripts" or
"code injection". In WordPress this needs a theme or plugin that lets you add HTML to the
footer. We have tested a plain HTML page, not each builder.

### React, Next.js and other single-page applications

There is no npm package yet. Load the script once and remove the chat when the component goes:

```jsx
useEffect(() => {
  let widget;
  let gone = false;
  const script = document.createElement('script');
  script.src = 'https://vforge-tech.github.io/Scout.io/widget/v1/scout-widget.js';
  script.onload = () => {
    if (!gone) widget = window.ScoutWidget.init({ chatbotId: '...', apiUrl: '...' });
  };
  document.body.appendChild(script);
  return () => { gone = true; widget?.destroy(); script.remove(); };
}, []);
```

### Sites with a content security policy

Allow the script and the server:

```
script-src https://vforge-tech.github.io; connect-src https://YOUR-SCOUT-SERVER
```

The short `ScoutWidget.init` script also has to be allowed: move it into a file of your own or
give it a nonce. Without `style-src 'unsafe-inline'` the chat works, but small animations are
missing and the browser console mentions it.

## Options

All of these go into `ScoutWidget.init({ ... })`:

| Option | Default | Meaning |
|---|---|---|
| `chatbotId` | needed | Which chatbot answers |
| `apiUrl` | `http://localhost:8000` | Your Scout.io server, without a path |
| `theme` | `'light'` | `'light'` or `'dark'` |
| `position` | `'bottom-right'` | Or `'bottom-left'` |
| `primaryColor` | blue | Button and visitor's messages, as `'#9a3412'`. Choose one on which white text can be read |
| `welcomeMessage` | `'Hello! How can I help you today?'` | The first message |
| `placeholder` | `'Type a message...'` | Text in the empty field |
| `showBranding` | `true` | The line "Powered by Scout.io" at the bottom |
| `customerId` | none | Your own id for a signed-in visitor, see below |
| `onMessageSent`, `onMessageReceived` | none | Functions that get the text, for example for your statistics |
| `onError` | none | A function that gets the error |

With the dark theme, another colour, the left corner and another welcome message:

![The chat in dark colours on the left](docs/images/manual/10-options.png)

`init` returns the chat, so that your own button can open it:

```js
const chat = ScoutWidget.init({ /* ... */ });
document.querySelector('#help').addEventListener('click', () => chat.open());
// also: chat.close() and chat.destroy()
```

The title "Scout Assistant" cannot be changed yet.

## Your customers' data

- The chat sends what a visitor writes to your Scout.io server, which passes it with matching
  passages of your documents to the model provider that is set up there. Say so in your privacy
  notice.
- `chatbotId` is visible to everyone, and that is fine: it only allows asking questions. Never put
  an API key (`sco_...`) into a web page.
- For signed-in visitors, pass your own id as `customerId`. Then you can export or delete that
  person's conversations later: [how](docs/operations/security-and-compliance.md#43-export-and-deletion-for-one-customer).
  Use an internal number rather than an email address. Conversations without an id cannot be found
  this way.
- The widget remembers the colour theme in the browser (`scout-widget-theme`). It sets no cookies.

## When something does not work

| What you see | What to do |
|---|---|
| No button in the corner | Open the browser's console (F12). `ScoutWidget is not defined`: the script was blocked, by an ad blocker or a content security policy. Also check that the code is on this page |
| "The chat server cannot be reached" | Is `apiUrl` right and does `<apiUrl>/health` open? On an `https://` site it must be `https://` too. Some free hosts need about a minute to wake up |
| "Chatbot not found" | `chatbotId` is wrong, or the chatbot was deleted |
| "Too many requests" | One visitor may send 20 messages a minute. Wait a moment |
| The chatbot does not know the answer | Is the source **Synced**, and is the answer in it? Try the same question in the playground |
| Answers start with `[mock]` | The server runs with the test model. Whoever runs it sets `MOCK_LLM=false` and a model key |

## More

- [Client guide](docs/guides/client-guide.md): team, analytics, billing, two-factor sign-in
- [Developer guide](docs/guides/developer-portal-guide.md): API, keys, limits
