# A share link opens one result without an account

*Decided by the maintainer on 2026-12-24.*

Someone who may see a result can make a link that opens it for a person with no account. A link has one of two modes: **view**, or **view and download**, which adds the processed data. It lasts 7, 30 (the default), 90 or 365 days, and can be ended at once.

- **Who.** Whoever may see a result may share it, and may list and end every link to it: staff, and the members of its group. A link works only while the person who made it may still see the result. Until signing in uses the rules of `access.py`, whoever is let in sees everything, so may share anything. A hub that does not know who asks shares nothing, and opens no link.
- **What it shows.** The figures, tables and plots, the pipeline, its programs' versions, and when it finished. The hub builds this apart from the result, taking each field by name (`SHOWN` in `shares.py`), so a new field or summary version is not shared until someone adds it. Left out: the dataset, sample, project, group and people; workers, paths, commands and settings; hashes and ids of records; and whatever a program said in its own words. A display block that names a folder, the images or the machine is left out whole.
- **What it gives.** The files with the roles `merged`, `unmerged`, `model` and `map_coefficients`, exactly as made. Never images, logs, reports or any other role. A file's name, and what a program wrote inside it, go with it; the dialog says so.
- **The token.** 256 random bits, kept only as a hash. The link is `/shared/{id}#{token}`: browsers do not send what follows `#`, so it is in no server's or proxy's log. The page takes it out of the address bar and gives it to the hub in a request's body, for a cookie that is `HttpOnly`, `SameSite=Strict`, sent to that link's addresses alone, and kept 12 hours. The token may stay in the visitor's own browser history.
- **What it reaches.** Three addresses under `/api/v1/shared/{id}`. Every other address of the hub refuses it, as one added later will, and a test asks them all.
- **When it does not work.** Unknown, ended, expired, and made by someone who has lost access: all get the same answer. Wrong tries from one address are slowed; a right token is never refused for them.
- **A superseded result** still opens, saying that it was wrong and has been corrected. The link does not lead to the new one.
- **The record.** Making, ending, opening and downloading are events of the result's dataset. The visitor's address is not kept.

## Why

A crystallographer often has to show a result to a collaborator or reviewer who has no reason to have an account. Without links they send screenshots, or files with no account of how they were made.

## Considered Options

- **The token in the address's path.** Simpler, but it would be in every log on the way, and in the `Referer` header.
- **Sending the result as it is, and hiding parts in the page.** Rejected: anyone can read what the hub sent.
- **An account for each visitor.** Rejected: it is the step a link is for avoiding.
- **A link that follows a result to its correction.** Rejected: the new result was not what its maker chose to share.

## Consequences

- A link opens for whoever holds it. It can be passed on, and what was downloaded cannot be called back.
- An outside person can open a link only once the hub can be reached from outside: sign-in switched on, the public address live, its certificate, and the site's firewall and proxy. None of that is part of this decision.
- A new summary version needs its fields named in `SHOWN`, and a new role of processed data adding to `SHARED_ROLES`; until then a link leaves them out.
