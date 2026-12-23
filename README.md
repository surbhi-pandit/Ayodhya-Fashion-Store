<div align="center">
  <img src="static/pwa/icons/icon-192.png" alt="Ayodhya Fashion Store Logo" width="96" height="96" />

  <h1>Ayodhya Fashion Store</h1>
  <p><strong>Full-Stack Multi-Role E-Commerce Marketplace &amp; Progressive Web App (Django 5.2)</strong></p>

  <p>
    <img src="https://img.shields.io/badge/Python-3.11%20%7C%203.12-3776AB?logo=python&logoColor=white" alt="Python" />
    <img src="https://img.shields.io/badge/Django-5.2-092E20?logo=django&logoColor=white" alt="Django 5.2" />
    <img src="https://img.shields.io/badge/PWA-Installable-c26d4a" alt="PWA Installable" />
    <img src="https://img.shields.io/badge/Database-SQLite-003B57?logo=sqlite&logoColor=white" alt="SQLite" />
    <img src="https://img.shields.io/badge/CI-GitHub%20Actions-2088FF?logo=githubactions&logoColor=white" alt="GitHub Actions CI" />
  </p>

  <p>
    A responsive, Amazon &amp; Flipkart-inspired Indian e-commerce marketplace featuring multi-vendor RBAC dashboards, AI shopping recommendations, installable PWA support, automated product image management, and custom PDF tax invoices with embedded branding.
  </p>
</div>

> **Demo Data Notice:** Seeded products, brands, reviews, promotional offers, and payment sandboxes are demonstration listings intended for portfolio and software engineering showcase purposes.

---

## Table of Contents

- [Key Features](#key-features)
- [Tech Stack](#tech-stack)
- [Project Structure](#project-structure)
- [Local Setup & Installation](#local-setup--installation)
- [Environment Variables](#environment-variables)
- [Management Commands](#management-commands)
- [Key Routes & Dashboards](#key-routes--dashboards)
- [REST API Endpoints](#rest-api-endpoints)
- [Demo Coupons](#demo-coupons)
- [Testing & CI](#testing--ci)
- [Production Security Notes](#production-security-notes)
- [Roadmap & Documentation](#roadmap--documentation)

---

## Key Features

### Storefront & Catalog
- **8 Categories, 24 Brands & 76+ Seeded Products** across Mobiles & Accessories, Laptops & Computers, Electronics, Smartwatches & Wearables, Home & Kitchen Appliances, Fashion & Lifestyle, Furniture & Home, and Books / Toys / Grocery / Automotive.
- **Click-to-Open Product Filters** (`/shop/`): Clean toolbar placing a **Filter** button beside **Sort**, opening an accessible right-side drawer on desktop and a vertically scrollable bottom sheet on mobile (`<= 760px`). Supports category, brand, price range, minimum rating, minimum discount, keyword search, in-stock toggle, and limited-period offers—with an active filter count badge, unsaved-change reset on close/`Escape`, and full query-preserving pagination.
- **Category-Scoped Search & Autocomplete**: Live product, brand, and recent-search suggestions powered by `/api/search-suggest/`.
- **AI Shopping Assistant**: Dedicated `/ai-finder/` page plus a floating instant-search widget for natural-language recommendations and "Frequently Bought Together" pairings.

### Mobile-First Navigation & PWA
- **Responsive Header & Natural Scrolling Sub-Navbar**: On viewports `<= 760px`, the search bar shifts cleanly to a full-width second row of the navbar (no cramped hamburger menu), and the delivery location + **Shop All / Deals / Categories** bar scrolls away naturally with the page to maximize product browsing space while staying sticky on desktop.
- **Installable Progressive Web App (`Ayodhya Fashion Store`)**: Root-scoped `/manifest.json`, `/sw.js` (versioned cache `ayodhya-v6` with strict network-only exclusions for auth/checkout/cart/orders/API routes), maskable/standard/Apple touch icons, offline fallback page (`/offline/`), safe update prompt, and custom install UI.
- **Light / Dark Mode**: Persistent theme toggle across the entire storefront and dashboards.

### Product Details, Cart & Checkout
- **Product Detail Page**: Multi-image gallery with hover zoom, variants, live Indian 6-digit PIN-code delivery & COD check, specs table, warranty details, customer reviews, and wishlist toggle.
- **Cart, Wishlist & Saved Addresses**: Persistent database-backed cart/wishlist for signed-in users, saved delivery address management with default selection, and standard/express shipping options.
- **5 Payment Flows**: UPI 15-minute live gateway simulation, Credit/Debit Card, Net Banking, Razorpay Test Sandbox, and Cash on Delivery (COD).

### Order Lifecycle, Notifications & PDF Invoices
- **Order Tracking & Returns**: Order history, detail timeline, cancellation with automatic inventory restoration, and return/replacement requests.
- **Branded PDF Tax Invoices** (`/orders/<order_number>/invoice.pdf`): Standards-compliant pure-Python **PDF 1.4** generator embedding the **Ayodhya Fashion AF** logo (`static/pwa/icons/icon-512.png`) via **Pillow** + `zlib` (`/FlateDecode` RGB Image XObject) with no heavyweight PDF library dependency. Includes GSTIN, order/payment metadata, customer/shipping address, itemized rows, discount breakdown, shipping, and grand total.
- **Order & Seller Notifications**: Email and SMS dispatch with local file/log fallbacks (`sent_notifications/`) for development.

### Multi-Role Dashboards (RBAC)
- **Customer Dashboard (`/customer-dashboard/`)**: Profile, reward points, orders, wishlist, and saved addresses.
- **Seller Portal (`/seller-dashboard/`)**: Seller registration (`/account/register/seller/`), approval status workflow, product CRUD, image management, order fulfillment status updates, earnings summary, and reviews.
- **Admin Dashboard (`/admin-dashboard/` & `/dashboard/`)**: Marketplace analytics KPIs, seller approval/management, customer directory, order/return management, product CRUD, coupons, offers, categories, brands, and review moderation.

### Automated Product Image Manager
- Modular image discovery, validation, optimization (WebP thumbnails + processed sizes), and reporting pipeline under `store/image_automation/` invoked via Django management command.

---

## Tech Stack

| Layer | Technology |
| --- | --- |
| **Backend** | Python 3.11 / 3.12, Django 5.2 |
| **Database** | SQLite (default local setup) |
| **Frontend** | Django Templates, HTML5, CSS3 (Light/Dark themes), Vanilla JavaScript |
| **PWA** | Web App Manifest, Service Worker, Cache Storage API, Offline Fallback |
| **Media & PDFs** | Pillow (`10.4–12.x`), Python stdlib `zlib` (PDF 1.4 generator) |
| **HTTP & Config** | `requests`, `python-dotenv` |
| **CI/CD** | GitHub Actions (`ubuntu-latest`, Python 3.11) |

---

## Project Structure

```text
Ayodhya-Fashion-store/
├── .github/workflows/
│   └── ci.yml                       # Automated checks, migration check & tests
├── config/
│   ├── settings.py                  # Django configuration & env loading
│   └── urls.py                      # Root URL routing
├── static/
│   ├── pwa/                         # manifest.json, sw.js, offline.html, pwa.css/js, icons/
│   └── store/                       # styles.css, app.js, category/hero assets
├── store/
│   ├── image_automation/            # Automated product image discovery & processing
│   ├── management/commands/
│   │   ├── seed_store.py            # Seeds categories, brands, coupons & demo products
│   │   └── automate_product_images.py
│   ├── migrations/                  # Django database migrations
│   ├── api_views.py                 # JSON REST endpoints & address APIs
│   ├── cart.py                      # Session & DB cart management
│   ├── customer_views.py            # Customer dashboard views
│   ├── dashboard_views.py           # Staff / Admin dashboard views
│   ├── invoice.py                   # PDF 1.4 tax invoice generator with logo XObject
│   ├── models.py                    # Core e-commerce & RBAC models
│   ├── notifications.py             # Email & SMS notification helpers
│   ├── permissions.py               # Centralized RBAC guards
│   ├── pwa_views.py                 # Root-scoped /sw.js, /manifest.json, /offline/, /favicon.ico
│   ├── recommender.py               # AI shopping finder & pairing engine
│   ├── seller_views.py              # Seller portal views
│   ├── urls.py                      # App routes
│   ├── views.py                     # Storefront, catalog, cart, checkout & orders
│   ├── tests.py                     # Core storefront & order tests
│   ├── tests_addresses.py           # Saved address tests
│   ├── tests_image_automation.py    # Image automation tests
│   ├── tests_pwa.py                 # PWA manifest, SW, offline & meta tests
│   └── tests_rbac.py                # Role-based access & isolation tests
├── templates/
│   ├── admin_dashboard/             # Admin seller & customer templates
│   ├── authentication/              # Seller registration template
│   ├── customer_dashboard/          # Customer overview template
│   ├── seller_dashboard/            # Seller portal templates
│   ├── store/                       # Storefront, catalog, product, cart, checkout, orders
│   └── base.html                    # Shared layout, navbar, sub-navbar, drawers & PWA UI
├── .env.example                     # Sample environment variables
├── manage.py
├── PWA_PUSH_NOTIFICATIONS.md        # Architecture notes for future Web Push support
├── requirements.txt
└── README.md
```

---

## Local Setup & Installation

### 1. Clone the repository
```bash
git clone https://github.com/<your-username>/<your-repo-name>.git
cd <your-repo-name>
```

### 2. Create and activate a virtual environment

**Windows (PowerShell):**
```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
```

**macOS / Linux:**
```bash
python3 -m venv .venv
source .venv/bin/activate
```

### 3. Install dependencies
```bash
pip install -r requirements.txt
```

### 4. Configure environment variables (optional)
```bash
cp .env.example .env
```
*(On PowerShell: `Copy-Item .env.example .env`)*

### 5. Migrate database, seed demo data, and run
```bash
python manage.py migrate
python manage.py seed_store
python manage.py createsuperuser   # Optional: access /admin/ and /admin-dashboard/
python manage.py runserver
```

Visit **http://127.0.0.1:8000/** in your browser.

---

## Environment Variables

All variables are optional for local development and can be configured in `.env` (never commit `.env` to Git):

| Variable | Default | Purpose |
| --- | --- | --- |
| `EMAIL_HOST_USER` | *(empty)* | Enable SMTP email delivery (defaults to local files under `sent_notifications/emails/`) |
| `EMAIL_HOST_PASSWORD` | *(empty)* | SMTP account/app password |
| `EMAIL_HOST` | `smtp.gmail.com` | SMTP server host |
| `EMAIL_PORT` | `587` | SMTP port |
| `EMAIL_USE_TLS` | `true` | Enable TLS for SMTP |
| `DEFAULT_FROM_EMAIL` | `Ayodhya Fashion <orders@ayodhyafashion.in>` | Sender email header |
| `KOVA_UPI_VPA` | `ayodhyafashion@okaxis` | UPI Virtual Payment Address shown in the demo UPI gateway |
| `RAZORPAY_KEY_ID` | *(empty)* | Razorpay key identifier |
| `SERPAPI_API_KEY` | *(empty)* | API key for automated product image discovery |
| `IMAGE_SEARCH_PROVIDER` | `serpapi` | Provider used by `automate_product_images` |
| `IMAGE_CONFIDENCE_THRESHOLD` | `0.85` | Minimum match confidence for auto-assigned images |
| `MAX_IMAGES_PER_PRODUCT` | `5` | Maximum images stored per product (clamped `3–5`) |
| `IMAGE_DOWNLOAD_TIMEOUT` | `20` | Request timeout (seconds) for image downloads |
| `TWILIO_ACCOUNT_SID`, `TWILIO_AUTH_TOKEN`, `TWILIO_FROM_NUMBER` | *(empty)* | Enable Twilio SMS delivery (defaults to `sent_notifications/sms_log.txt`) |
| `FAST2SMS_API_KEY` | *(empty)* | Alternative Fast2SMS gateway key for SMS confirmations |
| `ENABLE_RATE_LIMITING` | `true` | Enable sliding-window rate limiting on auth & API routes |

---

## Management Commands

| Command | Description |
| --- | --- |
| `python manage.py seed_store` | Seeds categories, brands, active limited offer, coupons, and demo products |
| `python manage.py automate_product_images --all` | Discovers, validates, optimizes, and assigns images across the catalog |
| `python manage.py automate_product_images --missing-only` | Processes only products missing verified automated images |
| `python manage.py automate_product_images --category <slug>` | Processes products within a specific category |
| `python manage.py automate_product_images --product-id <id>` | Processes a single product by database ID |

---

## Key Routes & Dashboards

| Area | URL |
| --- | --- |
| Storefront Home | `/` |
| Product Catalog & Filters | `/shop/` |
| AI Shopping Assistant | `/ai-finder/` |
| Cart & Wishlist | `/cart/`, `/wishlist/` |
| Checkout & Orders | `/checkout/`, `/orders/` |
| Order PDF Tax Invoice | `/orders/<order_number>/invoice.pdf` |
| Account / Seller Signup | `/account/register/`, `/account/register/seller/` |
| Customer Dashboard | `/customer-dashboard/` |
| Seller Dashboard | `/seller-dashboard/` |
| Admin Dashboard | `/admin-dashboard/` (alias: `/dashboard/`) |
| Django Admin | `/admin/` |
| PWA Endpoints | `/manifest.json`, `/sw.js`, `/offline/`, `/favicon.ico` |

---

## REST API Endpoints

### Catalog, Search, Cart & Orders
- `GET /api/products/` — List/filter marketplace products
- `GET /api/products/<slug>/` — Product detail JSON
- `GET /api/search-suggest/?q=<query>` — Autocomplete suggestions & history
- `GET /api/check-pincode/?pincode=<6-digit>` — Delivery speed & COD availability check
- `GET /api/cart/` — Current cart summary
- `GET /api/wishlist/` — Current wishlist summary
- `GET /api/orders/<order_number>/` — Authorized order status JSON

### Saved Addresses
- `GET/POST /api/addresses/` — List or create saved addresses
- `GET /api/addresses/<id>/` — Retrieve address details
- `POST /api/addresses/<id>/update/` — Update address
- `POST /api/addresses/<id>/delete/` — Delete address
- `POST /api/addresses/<id>/default/` — Set default address
- `POST /api/addresses/<id>/select/` — Select address for checkout

---

## Demo Coupons

| Code | Discount | Minimum Order | Max Discount |
| --- | --- | --- | --- |
| `AYODHYA10` | 10% off | ₹499 | ₹2,500 |
| `WELCOME15` | 15% off | ₹999 | ₹3,500 |
| `FESTIVE20` | 20% off | ₹2,999 | ₹5,000 |
| `FLAT500` | Flat ₹500 off | ₹2,999 | — |
| `KOVA10` | 10% off (legacy partner code) | ₹0 | ₹2,500 |

---

## Testing & CI

Run the exact checks configured in [`.github/workflows/ci.yml`](.github/workflows/ci.yml):

```bash
python manage.py check
python manage.py makemigrations --check --dry-run
python manage.py test store --verbosity=2
```

Individual test suites can also be run directly:

```bash
python manage.py test store.tests store.tests_pwa store.tests_addresses store.tests_rbac store.tests_image_automation
```

---

## Production Security Notes

The repository defaults in `config/settings.py` are tuned for local development. Before deploying to production:
1. Move `SECRET_KEY` to an environment variable and rotate it.
2. Set `DEBUG = False`.
3. Restrict `ALLOWED_HOSTS` to your real domain(s).
4. Serve static/media files securely via WhiteNoise / CDN / object storage and enforce HTTPS (required for Service Worker installation and PWA features).
5. Migrate from SQLite to PostgreSQL for concurrent multi-vendor production traffic.

---

## Roadmap & Documentation

- **[PWA_PUSH_NOTIFICATIONS.md](PWA_PUSH_NOTIFICATIONS.md)** — Planned Web Push notification architecture.
