TikTok Shop Fee & Profit Calculator (2026 US & UK)

A lightweight, zero-dependency, single-file web calculator built with pure HTML, CSS, and JavaScript to help e-commerce sellers estimate real per-order profitability on TikTok Shop (US & UK).

✨ Key Features

Real-Time Unit Economics (onInput): Instantly calculates net profit per order, net profit margin, break-even selling price, and total fee deductions without page reloads.

2026 US & UK Market Presets: One-click switching between USD ($) and GBP (£) with built-in referral and facilitation/processing rate defaults.

Net-of-Discount Fee Logic: Accurately computes platform referral fees, creator facilitation/payment processing fees, and affiliate payouts based on the net buyer price after seller discounts.

Affiliate & Return Friction Modeling: Includes quick-select affiliate commission presets (0%, 10%, 15%, 20%), estimated return rate drag, and per-order ad spend (CPA).

SEO & Monetization Ready:

Built-in FAQPage JSON-LD structured data for rich search snippets.

Clear formula explanations and a worked unit-economics example.

Pre-configured responsive display ad slot below the results card with compliant spacing.

🚀 Quick Deployment (GitHub Pages)

Upload tiktok-shop-fee-calculator.html to your GitHub repository (rename to index.html if it is the root homepage).

Go to Settings → Pages in your repository.

Under Build and deployment, select Deploy from a branch (main branch, / (root) folder) and click Save.

Access your live tool via https://<your-username>.github.io/<repo-name>/ (or bind your custom domain under Custom domain).

🛠️ Customization

AdSense Integration: Locate #adsense-slot-results inside the HTML file and replace the placeholder text with your responsive AdSense <ins class="adsbygoogle"> snippet.

Default Fee Presets: Edit the REGION_CONFIG object in the <script> section to update default referral rates, processing rates, or refund administration estimates as platform policies evolve.

⚠️ Disclaimer

Default fee schedules and presets are provided for planning and estimation purposes only. Sellers should verify current category-specific referral rates, fulfillment fees, and tax obligations directly inside their TikTok Shop Seller Center.
