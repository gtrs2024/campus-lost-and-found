# Security showcase: Campus Lost and Found

**The problem:** if a lost and found page says "black umbrella, initials R.K. on
the handle", anyone can say "that's mine".

**Our answer:** the finder keeps some details private. A claimant has to describe
them without seeing them. The website's main job is to **keep a secret and check
who knows it**.

There are two sides, and they work differently on purpose:

- **Found:** someone has an item and doesn't know the owner. Staff check who the real
  owner is, so this side has the strong protection.
- **Lost:** an owner is looking for their item. Whoever has it can chat with them
  directly, and the two of them work out whose it is.

An item is marked **Done** only when it's built and tested, so this page never
claims more than the site really does. You can prove it by running the tests:

```bash
.venv/bin/python manage.py test
```

## The CIA triad

The three goals of security, and how this project meets each one.

| Goal | In simple words | What we do |
|---|---|---|
| **Confidentiality** | Only the right people can see it | Hashed passwords, login needed by default, role checks, private details in their own table and never searched, claims and their chats open only to the claimant and Staff, direct chats open only to the two people in them, posts never show who posted them, photos lose their hidden GPS location, backups are encrypted |
| **Integrity** | Only the right people can change it | Nobody can pick their own role, forms are protected from forgery, the database refuses invalid roles, only the finder can edit a post, posts lock while a claim is open, one winner per item, no approval before the item is at the desk, one-time handover code, chat messages can't be edited, name changes are recorded, an activity record that shows tampering |
| **Availability** | It works when people need it | Admins can't lock themselves out, photo size and number limits, limits on logins, claims, sign-ups, posts, reset emails and chats, a nonsense request can't crash a page, backups that are tested by restoring them |

## Roles and least privilege

**Role-based access control (RBAC)** means permissions come from your role, not
from who you are. **Least privilege** means each role gets only what its job needs.

| | Student | Staff | Admin |
|---|---|---|---|
| Own profile, with own name and posts | Yes | Yes | Yes |
| Someone else's profile | No | No | No, but Admin manages names and emails |
| Staff desk | No | **Yes** | No |
| Manage users and roles | No | No | **Yes** |
| Post and browse items | Yes | Yes | Yes |
| Edit a post | Own posts only, until it's handed in | Same | Same |
| Mark an item as received | No | **Yes**, except items they posted or claimed | No |
| See a post's private details | Own posts only | **Yes** | Own posts only |
| Remove a post | Own posts only | **Yes** | Own posts only |
| Claim an item | Yes, not their own posts | Yes, not their own posts | Yes, not their own posts |
| Review and decide claims | No | **Yes**, except items they posted or claimed | No |
| Start a chat about a claim | No | **Yes**, same exception | No |
| Read a chat about a claim | Only their own | **All**, same exception | Only their own |
| Start a direct chat about a lost item | Yes, by saying "I have this" | Same | Same |
| Read a direct chat | Only their own | Only their own, and **reported ones** they aren't part of | Only their own |
| Get a handover code | Own approved claim | Own approved claim | Own approved claim |
| See account activity, such as logins | No | No | **Yes** |
| See desk activity, such as approvals | No | **Yes**, same exception | No |

- **Even Admin is limited.** Admins control accounts but can't open the desk or
  read other people's private details, claims or chats, even reported ones. Splitting power like this
  is called **separation of duties**.
- **Even Staff are limited.** They can't decide about an item they posted or
  claimed, so cheating takes at least two people.
- **Private, with a way to get help.** Staff can't open a direct chat because they're
  curious. They can only when one of the two people reports it, and opening it is
  recorded.
- **Accounts are blocked, not deleted,** so nobody can erase the record of what
  happened by removing a user.
- **Private by default.** A new page needs a login unless we choose to make it
  public. If we forget, it stays locked. This is called **failing safely**.
- **Checked on the server, every time.** Hiding a button isn't security, because
  anyone can type the address. If someone loses a role or is blocked, it takes
  effect on their next click.
- **The database user is limited too.** The site doesn't use the database's
  all-powerful account.

## Highlight: how the secret stays secret

This is the heart of the project. Each post has two parts:

- The **caption** is public. It helps the owner think "that looks like mine!"
- The **private details** are the proof. Only the finder and Staff can read them.

| Layer | Protection | What it stops | Test that proves it |
|---|---|---|---|
| 1 | The form refuses a caption that repeats the private details | The finder giving the secret away by accident | `test_form_refuses_a_caption_that_gives_away_the_secret` |
| 2 | Private details have their own database table | A page that lists items showing them by mistake | `test_the_secret_is_never_even_loaded_for_other_people` |
| 3 | The server checks who is asking | Anyone but the finder and Staff reading them | `test_only_the_finder_and_staff_see_private_details` |
| 4 | Search only looks at the public parts | Guessing words until the item appears | `test_searching_for_the_secret_finds_nothing` |
| 5 | They are kept out of log messages | Reading them in the server's logs | `test_private_details_do_not_appear_in_logs` |

For everyone else the secret isn't just hidden on the page. **The database is never
even asked for it**, so there is nothing to find by looking at the page's code.

## Highlight: from claim to handover

A claim passes through several checks before anyone gets the item.

| Step | Protection | What it stops | Test that proves it |
|---|---|---|---|
| 1. Claim | 3 tries in a row per item, then a 3-hour wait. 10 claims a day in total | Guessing until something is right (**brute force**) | `test_three_in_a_row_then_a_three_hour_wait` |
| 2. Lock | The finder can't edit or remove a claimed post | Changing the "right answer" to suit a friend | `test_post_is_locked_while_a_claim_is_open` |
| 3. Review | A person compares the answers. Staff can't judge their own claim or find | **Conflict of interest** | `test_staff_cannot_judge_their_own_claim_or_find` |
| 4. Chat | Only Staff can start one, and its first message is neutral | A bluffer learning that their guess was close | `test_opening_a_chat_gives_nothing_away` |
| 5. Received | Staff can only approve once an item is marked as being at the desk | Approving something that never arrived | `test_claiming_is_allowed_but_approving_is_not` |
| 6. Approve | The database accepts one winner per item | Two staff approving different people at the same moment (a **race condition**) | `test_two_staff_approving_different_people_gives_one_winner` |
| 7. Handover | A 6-digit code shown only to the winner | Someone else turning up and saying "that's me" | `test_the_right_code_returns_the_item` |

**The code** is made with a secure random generator, works once, lasts 15 minutes
and dies after 5 wrong tries. That leaves a guesser about a 1 in 200,000 chance per
code. It's stored hashed, like a password, so Staff can't look it up.

**We always know who had the item.** The record shows who posted it, which staff member
received it, who approved the claim and who handed it over. Being able to follow an item
from hand to hand is called **chain of custody**. Police use the same idea for evidence.

**The chat is evidence.** Every message records who sent it and when, and the site
has no way to edit or delete one. Being able to show who said what, so they can't
deny it later, is called **non-repudiation**.

## Highlight: private chats with a safety valve

On the Lost side, two people talk to each other without Staff. That's quick, but
strangers can be rude, lie or ask for money. So the chat is private **and** help is near.

| Layer | Protection | What it stops | Test that proves it |
|---|---|---|---|
| 1 | Posts never show who wrote them | Bothering people outside the site | `test_the_feed_shows_no_names_and_never_loads_the_secret` |
| 2 | A chat shows names only, no email | Collecting contact details | `test_both_can_talk_and_see_only_names` |
| 3 | Only those two can open it, not even Staff or Admin | Reading along | `test_nobody_else_can_read_or_write_or_press_a_button` |
| 4 | Either one can report it. Then it closes, and Staff can read it | Being left alone with a problem | `test_a_report_closes_the_chat_and_lets_staff_read_it` |
| 5 | Ending a chat first doesn't prevent a report | Being rude, then hiding it | `test_ending_the_chat_first_does_not_stop_a_report` |
| 6 | Staff can't handle a report about themselves | **Conflict of interest** | `test_staff_cannot_judge_a_chat_they_are_part_of` |
| 7 | 5 new chats a day | Sending "I have this" to everyone | `test_five_new_chats_a_day` |

A tip above every chat says to meet in a public place, ask about a detail that isn't in
the post, and never pay first.

**We keep little about people:** a name, an email and a role. No phone number, address or
birthday. What we don't have can't leak. This is called **data minimisation**.

## Highlight: the activity record

An **audit log** is a record of who did what, and when. Ours covers logins, role
changes, posts, claims, handovers, and every time Staff open private details or a
reported chat.

| Layer | Protection | What it stops | Test that proves it |
|---|---|---|---|
| 1 | Each line has a **fingerprint** of itself and the line before it, like links in a chain | Changing an old line without anyone noticing | `test_changing_a_line_shows` |
| 2 | A missing line breaks the chain | Deleting the line that proves what you did | `test_removing_a_line_shows` |
| 3 | Claims and all chat messages have fingerprints too | Changing a message directly in the database | `test_changing_or_removing_a_chat_message_shows`, `test_changing_a_message_in_the_database_shows` |
| 4 | It never stores passwords, codes, answers or private details | The record itself leaking secrets | `test_no_secrets_are_recorded` |
| 5 | Admin sees accounts, Staff see the desk, nobody sees both | Learning more than your job needs | `test_admin_sees_accounts_and_staff_see_the_desk` |
| 6 | Who chats with whom is kept, but not shown | Staff learning about private chats this way | `test_staff_do_not_see_who_chats_with_whom` |

The fingerprints are made with the site's `SECRET_KEY`, so someone who only has the
database can't make new ones that fit. To check the whole chain:

```bash
.venv/bin/python manage.py check_activity
```

## Attacks we thought about

| Attack | What the attacker tries | Our defence | Status | Test that proves it |
|---|---|---|---|---|
| Stolen database | Read everyone's passwords | Argon2 hashing | Done | `test_password_is_stored_hashed_with_argon2` |
| Privilege escalation | Add `role=admin` to the sign-up form | The form ignores fields it doesn't expect | Done | `test_attacker_cannot_choose_their_own_role` |
| Broken access control | Type `/staff/` or `/admin/` directly | Role check on the server | Done | `test_each_role_opens_only_its_own_pages` |
| Account discovery | Use login errors to learn who has an account | The same error every time | Done for login and password reset | `test_errors_do_not_reveal_who_has_an_account` |
| CSRF | Trick your browser into sending a form | A secret token in every form | Done | `test_forms_without_csrf_token_are_refused` |
| XSS (cross-site scripting) | Put a script in their name, claim or chat message | Text is shown as text, never run | Done | `test_name_cannot_inject_html`, `test_html_in_claims_and_messages_is_shown_as_text` |
| Session fixation | Plant a session ID before you log in | A new ID at every login | Done | `test_session_id_changes_at_login` |
| Open redirect | Send you to a fake site after login | Only our own addresses are allowed | Done | `test_login_never_redirects_to_another_website` |
| Reset link reuse | Use an old password reset link | Works once, for 1 hour | Done | `test_link_changes_the_password_and_works_once` |
| Secret leaks through search | Search "R.K." and see what appears | Search never reads private details | Done | `test_searching_for_the_secret_finds_nothing` |
| IDOR (insecure direct object reference) | Change the number in `/items/7/edit/` | Check who owns the post every time | Done | `test_only_the_finder_can_edit` |
| SQL injection | Type database commands into the search box | Django keeps what you type separate from commands | Done | `test_sql_injection_does_nothing` |
| Fake photo | Upload a program named `umbrella.jpg` | Pillow looks inside the file | Done | `test_fake_photos_are_refused` |
| Path traversal | Name a file `../../settings.py` to overwrite our code | The name is thrown away and replaced | Done | `test_uploaded_file_name_is_never_used` |
| Guessing the secret | Send claim after claim | A wait after 3 tries, and 10 claims a day | Done | `test_ten_a_day_across_all_items` |
| Beating the limit | Send many claims at the same instant | The database handles them one at a time | Done | `test_sending_many_claims_at_once_does_not_beat_the_daily_limit` |
| Reading someone's chat | Change the number in `/chats/7/` | Only that claimant and Staff can open it | Done | `test_only_the_claimant_and_staff_can_read_or_write` |
| Changing the evidence | Edit or delete a chat message | The site refuses, even for Staff and Admin | Done | `test_messages_cannot_be_changed_or_deleted` |
| Tricking Staff into leaking | Get them to repeat the private details | Messages and reasons that copy them are refused | Done | `test_staff_cannot_leak_the_secret_by_accident` |
| Guessing the handover code | Try many codes at the desk | The code dies after 5 wrong tries | Done | `test_five_wrong_tries_kill_the_code` |
| Reusing a handover code | Use an old code again | It's deleted when used, and expires | Done | `test_a_code_works_only_once` |
| Password guessing | Try thousands of passwords | 5 wrong ones, then a 15-minute wait | Done | `test_five_wrong_passwords_then_even_the_right_one_waits` |
| Password spraying | Try one common password on many accounts | 30 wrong ones from one address, then a wait | Done | `test_thirty_wrong_passwords_across_many_accounts` |
| Guessing all at once | Send many guesses at the same instant | Each try is counted before the password is checked | Done | `test_guessing_all_at_once_does_not_beat_the_limit` |
| Pretending to be many computers | Fake the address in the request | We only trust the real connection | Done | `test_a_made_up_address_does_not_help` |
| Locking someone out | Type wrong passwords for them on purpose | The wait is per account and address together | Done | `test_nobody_can_lock_the_real_owner_out` |
| Using the other login page | Guess at `/admin/login/` instead | It sends everyone to the one login page | Done | `test_there_is_only_one_login_page` |
| Filling the server | Upload something enormous | Refused before reading any of it | Done | `test_huge_uploads_are_refused_before_reading_them` |
| Decompression bomb | A tiny file that unpacks into a giant picture | At most 50 megapixels | Done | `test_pictures_with_too_many_pixels_are_refused` |
| Covering your tracks | Change or delete lines in the activity record | The chain of fingerprints breaks | Done | `test_changing_a_line_shows` |
| Changing someone's lost post | Use its number in `/lost/7/edit/`, or press its buttons | Check who owns the post every time | Done | `test_only_the_owner_can_change_a_post` |
| Reading a private chat | Change the number in `/lost/chats/7/` | Only its two people can open it | Done | `test_nobody_else_can_read_or_write_or_press_a_button` |
| Impersonation | Change your name to "Staff desk" to trick people | Official-looking names are refused, also with hidden letters | Done | `test_nobody_can_pretend_to_be_staff` |
| Hiding behind a new name | Do something bad, then rename yourself | Every change is recorded, 3 a day at most | Done | `test_changing_your_name_is_recorded` |
| Using a computer left logged in | Change its owner's password | The old password is needed, with 5 tries | Done | `test_guessing_the_old_password_is_limited` |
| Staying logged in with a stolen password | Keep using the account after its owner changes the password | All other devices are logged out | Done | `test_other_devices_are_logged_out` |
| Finding out who posted | Look for someone else's profile | There is no such page | Done | `test_there_is_no_page_for_someone_elses_profile` |
| Flooding the feed | Push your posts to the top again and again | "Post again" once a week, 5 lost posts at a time | Done | `test_post_again_goes_to_the_top_only_once_a_week`, `test_five_posts_in_the_feed_at_a_time` |
| Changing the post after handing it in | Edit the "right answer" once Staff have the item | The finder can't edit it any more | Done | `test_the_finder_cannot_change_the_post_after_handing_it_in` |
| Stealing a backup | Copy the file and read everyone's secrets | Encryption, with the key kept elsewhere | Done | `test_nothing_in_the_file_can_be_read` |
| A script that slips past us | Find one place where we forgot to show text as text | A **Content Security Policy**: the browser only runs scripts from our own files | Done | `test_every_page_only_allows_our_own_scripts` |
| Listing who has an account | Ask the sign-up page about one email after another | 10 answers an hour from one address | Done | `test_ten_answers_an_hour_about_who_has_an_account` |
| Filling someone's inbox | Ask for hundreds of password reset emails for them | 3 an hour per person, without showing it | Done | `test_three_reset_emails_an_hour_per_person` |
| Burying the feed | Post hundreds of made-up found items | 10 a day per person. Staff can post more | Done | `test_ten_found_posts_a_day_but_staff_can_post_more` |
| Crashing a page | Send a request that makes no sense | It gets an ordinary answer | Done | `test_a_nonsense_size_does_not_crash_the_site` |
| Taking an email at the same moment | Two people sign up with one email at the same instant | The database accepts one, and the other gets a polite message | Done | `test_one_gets_the_account_and_nobody_sees_a_crash` |

## Highlight: how a photo upload is protected

**Defence in depth** means using several protections, so if one fails, the next
one still helps.

| Layer | Protection | What it stops | Status |
|---|---|---|---|
| 1 | You must be logged in | Strangers uploading files | Done |
| 2 | 3 photos per post, 5 MB each | Huge files being saved on the server | Done |
| 3 | Pillow checks it's a real JPEG, PNG or WebP | A program renamed to `umbrella.jpg` | Done |
| 4 | A new random file name | Overwriting files, or guessing their names | Done |
| 5 | Browsers are told "this is an image, don't guess" | Code hidden inside being run as a web page | Done |
| 6 | You must be logged in to view it | Copied photo links working for outsiders | Done |
| 7 | Too-big uploads are refused before they're read | Filling the server's disk or memory | Done |
| 8 | At most 50 megapixels | A giant image using up the computer's memory | Done |
| 9 | Only a clean copy is saved, never the original | Hidden GPS location, and most hidden extras | Done |

The uploaded file is only ever **read as data**. It is never run as a program.

## Highlight: backups you can trust

- **Locked.** A backup holds every private detail, so it's **encrypted** with a key
  from `.env`. Encryption also notices if even one letter of the file was changed.
- **Tested.** A backup nobody has tried might not work. `check_backup` really restores
  it into a temporary database, looks for missing photos and tampering, and then
  throws that database away.
- **Old ones keep working.** When the site gets new features, older backups miss the
  newest tables. Checking and restoring add them.
- **Safe to bring back.** Restoring always makes a new database, so it can't
  overwrite the current one by accident.

## Highlight: we attacked our own site

In Phase 5 we attacked a copy of the finished site, the way an outsider would. The full
story, with results before and after, is in our written report.

- **35 checks, 1,945 tries.** Most were refused the first time.
- **What we found and fixed:** six weak spots from the attacks, and two smaller ones from
  reading the settings and forms. Each has a test in `security/tests/test_attacks.py`.
- **Then we did it all again.** After the fixes, all 35 checks held.

| Problem | Before | After |
|---|---|---|
| Reset emails to one person | No limit | 3 an hour |
| Asking the sign-up page who has an account | No limit | 10 answers an hour |
| Found posts by one student | No limit | 10 a day |
| Content Security Policy | Missing | On every page |
| A request with a nonsense size | The page crashed | A normal answer |
| Several sign-ups with one email at the same moment | A crash | A polite message |
| Crashes on a real server | Not written down | Written down |
| Example text on the found form | Gave away a practice item's secret | A different example |

## How we test it

- **We act like the attacker.** The tests try the attacks marked Done above.
- **We test the tests.** We broke the security on purpose in 95 ways (7 in Phase 1,
  12 in Phase 2, 13 in Phase 3, 18 in Phase 4, 33 for the changes after it and 12 in Phase 5), such as
  letting search read the private details. Three breaks slipped past at first, because
  three tests were too weak. We fixed those tests and tried again. Now all 95 are caught.
- **We test real races.** Some tests press the button several times at the same
  instant, because that's when this kind of bug appears.

## Explain it in 30 seconds

> "Most lost and found pages give away the proof of ownership. Ours keeps it
> secret. The finder records private details, and the claimant has to describe
> them. Staff compare the answers, question people in a chat that can't be edited,
> and hand the item over with a one-time code. People who lost something can also post it
> and chat privately with whoever has it, and Staff can only read that if it's reported. Everyone gets only the access their
> role needs, an activity record shows if anyone tampered, and we wrote tests that
> attack our own site to check it holds up."
