# Branding

"Runcify" is the name of the code. The name your customers see is a setting.

## In the admin, at once and without a restart

- Branding: name, logo, icon, colours, support address, headline and texts of the home page, legal pages, and the domain of the free addresses.
- FAQ, feature cards, comparison table, footer links, social links, team, help pages, and the title and description of each public page.

The web app reads them from `GET /api/branding/`. When that fails it falls back to neutral values. Browsers keep an old icon for a while.

## In the code

`python manage.py rebrand` renames images, services and variables as well. See [rebrand and fork](26-rebrand-and-fork.md).

## Outside the platform

- The domain: DNS and `./install.sh` with the new name.
- The sender of e-mail: SPF and DKIM at your mail provider, then the sender in the admin.

## One brand per installation

Several brands on one installation are not supported. Run an installation for each.
