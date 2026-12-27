# Campus Lost and Found

A lost and found website for a college campus, where you have to prove an item is yours before
you get it back. Built with Django and PostgreSQL as a cybersecurity project.

![The feed, with lost headphones at the top](docs/screenshots/feed.jpg)

## The idea

If a lost and found page says "black umbrella, initials R.K. on the handle", everyone who read it
can say "that's mine" and describe it perfectly.

So here a found item has two descriptions. The **caption** is public and helps the owner
recognise it. The **private details** are hidden, and whoever claims the item has to describe
them without having seen them.

## How it works

Finding something and losing something are different problems, so they work differently.

| | You found something | You lost something |
|---|---|---|
| **The question** | Who does this belong to? | Who has my item? |
| **What you post** | A caption, private details and photos | A caption and photos |
| **Who checks the owner** | Staff at the lost and found desk | The two people, in a private chat |
| **How it's returned** | At the desk, with a one-time code | They agree where to meet |

This is what happens to a found item:

```mermaid
flowchart TD
    A[Someone finds an item] --> B[Posts a public caption<br>and private details]
    B --> C[Hands it in at the staff desk]
    B --> D[People who think it's theirs<br>describe the hidden details]
    C --> E[Staff mark it as received]
    D --> F[Staff compare the answers]
    E --> F
    F -->|Not sure| G[Staff ask questions in a chat]
    G --> F
    F -->|Wrong| H[Claim rejected]
    F -->|Right| I[Claim approved]
    I --> J[Owner gets a 6-digit code]
    J --> K[Tells it to Staff at the desk]
    K --> L[Item returned]
```

**Other people never see the private details.** The page doesn't even ask the database for them.

![A found item as other people see it, with the private details hidden](docs/screenshots/found-item.jpg)

**Staff compare the claims.** Here Meera knew about the initials. Ravi only repeated what the
caption already says.

![Two claims next to each other, with the private details above them](docs/screenshots/compare-claims.jpg)

**On the lost side, the two people talk directly.** Nobody else can read the chat unless one of
them reports it.

![Two students working out whose headphones they are](docs/screenshots/direct-chat.jpg)

[docs/PAGES.md](docs/PAGES.md) shows every page. The people in the pictures are made up,
and the item photos are [free ones from other photographers](docs/PAGES.md#photo-credits).

## Security

There are three roles. **Students** post, claim and chat. **Staff** run the desk, but never decide
about an item they posted or claimed themselves. **Admin** manages accounts and can't see claims.

| What could go wrong | What the site does |
|---|---|
| Someone guesses until a claim is right | Three claims in a row on one item, then a three-hour wait |
| Someone else turns up to collect the item | A 6-digit code that only the owner sees. It works once, for 15 minutes |
| Two staff approve different people at the same moment | The item is locked while a claim changes, so only one approval counts |
| Someone guesses passwords | Five wrong tries on an account, then a 15-minute wait |
| A harmful file is uploaded as a photo | Only real images pass, and only a clean copy is saved, without the GPS location |
| Someone changes the records in the database | Each line carries a fingerprint of the line before it, so a changed line shows |

[SECURITY.md](SECURITY.md) has all the attacks, the defences, and the test that proves each one.

## Testing

- **260 automatic tests**, many of which act like an attacker.
- **95 deliberate breaks**, to see if the tests notice when the security is damaged. Three slipped
  past at first, so those tests were fixed. Now all 95 are caught.
- **35 attack checks with 1,945 tries** on a copy of the finished site. 29 held the first time. Eight
  problems were fixed, and then all 35 held.

## Choices I made, and why

- **Lost and found stay separate.** Finding an owner needs proof. Finding your own item only needs a
  way to talk.
- **Staff decide who gets a chat.** If every claimant could write to the desk, Staff would be
  buried in messages.
- **Three tries, then a wait.** One try is unfair to someone who forgot a detail, and unlimited tries
  invite guessing.

## Run it yourself

You need Python 3.13 and PostgreSQL 18. [SETUP.md](SETUP.md) has every step to
run it on your own computer.
