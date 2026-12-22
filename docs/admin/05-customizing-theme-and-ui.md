# Customizing the look

## Without touching code
**Brand configuration** controls the product name, logo, favicon, primary colour, support e-mail, default site domain, home headline and SEO texts. Home content is edited under **Home page feature cards**, **FAQ**, **Comparison table**, **Team members** and **Social links**. To rename the product everywhere in one go:

```bash
python manage.py rebrand --name "Acme Cloud" --support-email help@acme.test --domain apps.acme.test --color "#0EA5E9" --dry-run
python manage.py rebrand --name "Acme Cloud" --support-email help@acme.test --domain apps.acme.test --color "#0EA5E9"
```

See [Run it under your own name](../dev/26-rebrand-and-fork.md) for a full fork.

## In code
The web app's look lives in two stylesheets in `frontend/src`:
- `index.css`: layout and components.
- `theme-paper.css`: the colours, type and "printed paper" style, loaded last. Change the variables at the top (`--brand`, `--ink`, `--paper`, `--surface`, `--serif`, radii and shadows) to re-theme everything. Dark mode has its own block.

The primary colour set in Brand configuration overrides `--brand` at run time. Motion respects the device's "reduce motion" setting.

Useful shortcuts: **Ctrl/Cmd+K** jumps to any page or project, **Ctrl/Cmd+B** collapses the sidebar, `/` opens quick jump.

The admin panel takes its colours from `UNFOLD` in `backend/runcify/settings.py` and extra styles from `backend/core/static/admin-theme.css`. The login page image is `backend/core/static/admin-login.svg`.
