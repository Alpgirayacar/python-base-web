# AGENTS.md — Project Rules

**pybase-web** — küçük siteler için başlangıç şablonu: tek FastAPI + Jinja2 uygulaması (herkese açık
site + `/admin` yönetim alanı), doğrudan PostgreSQL. Python 3.14 · uv · SQLAlchemy · Alembic · Docker.
Kardeş şablon: `python-base-big-layered` (API + site + panel); servis/repository/model kodu ortaktır.

## ⛔ Bu bir ŞABLON: üstüne proje yazılmaz

Bu repo (`github.com/Alpgirayacar/python-base-web`) **dondurulmuş bir şablondur**. Yalnızca yeni
projeler açmak için kopyalanır; hiçbir sitenin ya da müşterinin kodu buraya yazılmaz.

- `git remote -v` bu repoyu gösteriyorsa, buradaki görev yalnızca **şablonun kendisini** genel olarak
  iyileştirmek olabilir; bunu da insan açıkça "şablonu değiştir" dediyse yap.
- Bir siteye ya da müşteriye özel her istek (ad, logo, alan adı, ürün, içerik, deploy) burada
  **yapılmaz**. Dur ve önce yeni proje aç: GitHub'da "Use this template" ile yeni repo ya da klasörü
  kopyalayıp yeni bir repoya bağla (`README.md` → "Bu şablondan yeni proje başlatmak").
- Bu klasörde `git remote set-url`, proje adını değiştirme ya da şablon `main`'ine siteye özel commit
  **yasaktır**.

Bu şablondan açılmış bir projedeysen (`git remote -v` başka bir repo gösteriyorsa) bu bölümü ilk iş
olarak sil; yeni projenin kuralı değildir.

## Operating mode

**Mode: solo** — tek geliştirici, tek oturum. Ayrı rol (analist / reviewer / QA), ayrı oturum, segment
zinciri ve kanıt belgeleri **yoktur**; hiçbir kapı (gate) zorunlu değildir.

Akış: **mini-spec → kısa plan → "tamam" → kod → `scripts/check` yeşil → PR/merge.**
- Mini-spec: `specs/active/NNNN-<slug>.md`, `specs/TEMPLATE-mini.md`'den; birkaç kriter yeter.
- Plan: spec'in altına 3–10 satır. İnsan "tamam" der, kod başlar.
- Bitiş: `scripts/check` yeşil + kriter listesi işaretli. Spec `specs/done/`'a taşınır.
- Küçük düzeltme / tek dosyalık değişiklik: spec gerekmez, doğrudan yap, `scripts/check` çalıştır.

**Language: chat=tr · docs=tr** — kod İngilizcedir: Python'da, veritabanında ve yorumlarda Türkçe
yoktur (`scripts/check` → `no-turkish`); Türkçe arayüz metni yalnızca Jinja şablonlarındadır
(`app/templates`, hata metinleri `app/templates/partials/messages.html`).

## Invariant rules (solo mode)

1. **Tests are protected.** Weakening asserts, deleting or skipping tests to get to green is forbidden — always.
2. **Evidence over claims.** "Done" means `scripts/check` is green; say so only after running it.
3. **Uncertainty is surfaced, not assumed.** On ambiguity or a docs/code conflict, ask the human (one short question with a recommendation) instead of guessing.
4. **Proposal rule.** Options come with a recommendation; the human decides.
5. **Shipped specs in `specs/done/` are not edited** except for small factual corrections the human asks for.
6. **Layers hold.** `app.web` / `app.admin` reach data only through `app.service`; they never import each other (`lint-imports`).
7. **Every `/admin` route is in `app/admin/permissions.py`.** No entry = 403 for everyone; the unit test fails until the table matches.

## Where things live

| What | Where |
|---|---|
| How to run, commands, new project from the template | `README.md` |
| Architecture, layers & forbidden dependencies | `docs/architecture.md` |
| Domain language & business rules | `docs/domain.md` |
| Coding conventions | `docs/conventions.md` |
| Testing rules | `docs/testing.md` |
| Security rules | `docs/security.md` |
| Server deployment | `docs/deployment.md` |
| Specs | `specs/active/` · shipped → `specs/done/` · template `specs/TEMPLATE-mini.md` |
| Admin permission table (one place) | `app/admin/permissions.py` |
| The single verification command | `scripts/check` (steps: `scripts/check.conf`) |
