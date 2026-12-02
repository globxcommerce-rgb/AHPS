# aHPS – Odoo 20 custom modules

Custom modules for Advanced Helios Process Solutions Ltd (aHPS), implemented by Globx.

| Module | What it does |
|---|---|
| `ahps_kyc` | KYC for customers **and** suppliers: separate, locked online forms for customers and suppliers (the form follows *Registers As* on the contact), KYC tab and documents, workflow (Send KYC Link → Submitted → Approve / Reject), customer ID `CYYYY.NNN` / supplier ID `SYYYY.NNN`, customer categories as contact tags, duplicate-company warning, blocks sending/confirming quotations and posting invoices until the KYC is approved |
| `ahps_reports` | aHPS document layouts: Quotation (instruments / spare parts / service), Pro Forma Invoice, Customer Invoice / Credit Note, Request for Quotation, Purchase Order. Partner logos as uploadable records, quotation currency switch (EUR base price list → USD / KES), MD approval and signature |
| `ahps_sales` | FRD sales controls: top-up margin, quotation versions, price snapshot and re-validation, hard blocks (expired pricing, deposit, credit limit, overdue), expiry reminders, customer PO, invoice check, revenue category / supplier, price change requests |
| `ahps_cashflow` | Cash-flow forecast (bank balances, receivables, payables, manual inputs) by week or month |

`ahps_reports` depends on `ahps_kyc` (the customer ID is printed on quotations and PFIs); `ahps_sales` depends on `ahps_reports`. `ahps_cashflow` only needs Accounting.

## Install on staging

Install **aHPS Document Templates** from Apps; it pulls in **aHPS KYC (Customers & Suppliers)**.
Upgrading from 1.0: the upgrade migrates the KYC document types and reloads the KYC request email.

## Configuration after install

1. **Settings › Companies › aHPS Documents**: certificate of registration (e.g. `PVT-XYUE2P9`), signatory (`J. Mbugua`), handling charges text, sales / finance / operations contacts, PO special note, the PO invoice-address contact (Emmanuel Rurema), and which bank accounts to print.
2. **Company**: logo, address (`PO Box 1325 – 00621 Village Market`, Nairobi, Kenya), phone, email, and the KRA PIN in the *Tax ID* field.
3. **Bank accounts** of the company (Contacts › the company › Bank Accounts): set the bank name, the SWIFT code (BARCKENX) and the new **Account Currency** (KES / EUR / USD) on each account.
4. **Sales › Settings › KYC (aHPS)**: *Require approved KYC* switches the blocking on or off. *Public registration page* opens `/kyc/register/customer` and `/kyc/register/supplier`, where a new customer or supplier can register without being invited (both links can be copied from the setting).
5. **Customer number**: nothing to set. On approval the number continues after the highest number already used (customers `C2026.238`, suppliers `S2026.066`). Version 20.0.1.2.0 adds the C/S prefix to the imported IDs.
6. **Users**: Settings › Users › *KYC* = *KYC Officer* (Joyce) or *KYC Manager* (Emmanuel / Janet). Managers approve and reject KYCs and can edit customer IDs.
7. **Base price list (currency switch)**: Settings › Companies › aHPS Documents › *Base Price List* = the EUR price list. Keep the USD and KES exchange rates up to date (Accounting › Configuration › Currencies). On a quotation, changing *Quote Currency* converts all prices at the rate of the quotation date and switches to a price list in that currency (created automatically, based on the EUR list). The rate used is the day's rate × (1 + *FX Risk Factor*), default set on the company (aHPS Documents tab), changeable per quotation; a typed *Exchange Rate* still overrides it.
8. **Document design**: Settings › Companies › aHPS Documents › *Use aHPS Document Design*. Untick to print Odoo's standard layout (Settings › Document Layout) instead.
9. **Incoterm**: any Incoterm except EXW adds a *Shipping Charges* line (price to fill in) to the quotation; EXW removes it. *Delivery Terms* on the PDF come from the Incoterm and its location.
10. **Manual POs**: set *Sales Order* on a purchase order to link it; the sales order shows a *Supplier POs* button.
8. **Document logos**: Sales › Configuration › Document Logos. *Partner logo* entries are printed in the footer (in sequence order); the *Accreditation badge* is printed on invoices. Archive a logo to hide it.
9. **Products**: *HS Code*, *Country of Origin* and *Document Charge Type* (Shipping / Other) on the product form. Freight products should be set to *Shipping*, so they are totalled as Shipping / Total CPT on PFIs.

## KYC process

1. Create the company contact, then **Send KYC Link** (or copy the *Online KYC Form* link from the KYC tab and send it yourself). Set *Registers As* first: the link opens a customer-only or supplier-only form that the company cannot switch.
2. The company opens the link and picks **Customer** or **Supplier**:
   - both: company details, TIN, registration number, addresses (physical, postal, invoice, delivery), contact person, documents (certificate of incorporation, TIN certificate) and the declaration;
   - customers: type of company (End User + sector, or Reseller), procurement and finance contacts;
   - suppliers: authorized person, bank details (bank, account, currency, SWIFT, IBAN) and the extra documents (tax compliance, business license, bank letter).
3. On submit, the answers fill the contact: KYC fields, customer category tags, child contacts (linked to their roles), invoice / delivery addresses, bank account and KYC documents. The KYC becomes *Submitted* and KYC Managers get a *Review KYC* activity.
4. A KYC Manager approves (customer → customer ID; supplier → vendor) or rejects with a reason. On approval the company is emailed its customer or supplier ID. On rejection the company is emailed the reason and the form link (can be unticked in the reject popup); the form opens pre-filled with the reason on top, so they correct and resubmit.
5. Document types and which registration type needs them: Contacts › Configuration › KYC Document Types (*Applies To*, *Required*, *On Online Form*).

### Customer categories

Contact tags: **End User** (with Breweries, Soft Drinks, Water, Institutes, Wine & Spirits, Dairy, Food, Others) and **Reseller**. Add sectors as child tags of End User; they appear on the online form automatically.

### Document numbers (configuration, no code needed)

- Quotations / orders (`Q2026.153`): Sequences › *Sales Order* → prefix `Q%(year)s.`, padding 3.
- Purchase orders (`2026-053`): Sequences › *Purchase Order* → prefix `%(year)s-`, padding 3.
- Invoices (`INV2026087`): rename the first posted invoice of the journal to the wanted format. Odoo continues the sequence from it.
- PFI numbers (`PFI2026178`): sequence *aHPS Pro Forma Invoice*, assigned when the PFI is first printed.

## Not included yet

- Purchase order approval above an amount: standard Odoo (Purchase › Settings › *Purchase Order Approval*), amount to be confirmed by aHPS.
- Packing List: on hold until aHPS sends the details (article number and weights/volumes per product).
- Delivery Note: template received, not requested yet.

## Quotation approval and signature (ahps_reports 20.0.1.3.0)
* Company › aHPS Documents › *Pricing & Approval*: *Approval Above (EUR)* (default 50,000) and *Approval for Discounts*.
  Quotations over the limit or with a discount show "To Approve"; *Send* and *Confirm* are blocked until approved.
* *Request Approval* gives the approvers a to-do; members of **Sales › Quotation Approver** (the Managing Director) see *Approve*.
* *Approve & Sign* (any quotation) also prints the approver's signature and the *Company Stamp* on the quotation/PFI, in both designs.
  The approver draws or uploads the signature in My Preferences › *Document Signature*; the stamp is uploaded on the company.
* If the total, or any line's product, quantity, unit price or discount changes after approval, the approval and signature are removed (20.0.1.3.2).
* Odoo standard design: contact person and email, POS / QTY / ART. NO. / DESCRIPTION / UNIT PRICE / DISC (%) / TOTAL columns,
  highlighted notes, terms (delivery terms, port of loading, lead time, packing, gross weight, payment terms, handling charges).

* Quotations and PFIs print *Origin: … | HS Code: …* under each article, from the product (20.0.1.3.2).

## Sales controls (ahps_sales 20.0.1.0.0)

Install **aHPS Sales Controls** from Apps. Settings are on the company, *aHPS Documents* tab.

### Top-up margin (FRD 2.1)
* *Top-up (%)* on the quotation (next to the payment terms) sets every line; each line also has a *Top-up %* column.
  The unit price is the list price × (1 + top-up). Shipping Charges and other charge lines get no top-up.
* *Approval for Top-up Margin* (default on): a quotation with a top-up needs the MD's approval, like discounts.

### Versions (FRD 2.1)
* *New Version* copies the quotation as `Q2026.325.V1` (then `.V2` …), cancels the old one and links both
  (*Replaced by*, *Versions* button). The new version needs approval again.

### Price snapshot and expired quotations (CD-03, CD-06)
* A snapshot of every line (base EUR price today, day's rate, FX risk factor, quote rate, top-up, discount, quoted price)
  is saved when the quotation is sent, re-validated and confirmed (*Price Snapshots* button).
  The snapshot list also shows today's base price, today's price and the difference; red lines = aHPS exposed.
* After the expiration date, *Confirm* is blocked. *Re-validate Pricing* saves a new snapshot: if no line would be
  quoted higher today, the validity is extended (company quotation validity, default 30 days). If aHPS is exposed,
  only a Quotation Approver can re-validate; otherwise create a new version.
* Reminders: the salesperson gets a to-do *Expiry Reminder (days before)* (default 7) before expiry and the day after.

### Confirmation blocks (CD-06)
*Confirm* is blocked, with the reasons in a red banner, when:
* the pricing expired (see above);
* the customer has an invoice overdue by more than *Block Orders When Overdue More Than (days)* (default 90, 0 = off);
* the customer is **Advance** and the deposit is not received: the deposit is the posted customer payments that have
  this order in *Deposit For Sales Order* (Accounting › Customers › Payments); the payment is then matched with the
  final invoice as usual;
* the credit limit is exceeded (Accounting › Settings › *Customer Credit Limit*, limit on the customer).

The deposit and credit-limit blocks can be lifted by the MD: *Request Exception* → *Approve Exception*. The exception
is removed if the total goes up afterwards. Expired pricing and overdue invoices cannot be overridden.

Customer form, *Sales & Purchase* tab: *Payment Type* (Advance / Credit), *Deposit (%)* and *Payment Term Detail*
(e.g. LC / CAD details, copied to sales orders and invoices).

### Customer PO and invoice check (FRD 2.2)
* *Customer PO No.* (the standard Customer Reference), *Customer PO Date*, *Customer PO Total* and *Customer PO Document* on the order.
* A draft customer invoice shows a warning when it differs from the sales order (unit price, discount, quantity above
  ordered, currency, customer) or when the invoices of the order exceed the customer PO total.

### Revenue category and supplier (FRD 2.1, 8.1)
* Categories (Sales › Configuration › Revenue Categories): Haffmans Instruments, Haffmans Spare Parts, Sudmo Parts,
  Haffmans AMS, BMF Parts, AHPS Service, Others. Set *Revenue Category* on the products.
* The order takes the category and the first vendor of its largest line (can be changed); both can be grouped in the
  quotation list and in Sales › Reporting.

### Price list changes (FRD 2.1)
* *Comment* column on price list lines.
* With *Price Changes Need Approval* (default on), only Quotation Approvers can change price list lines or product
  sales prices. Others create a *Price Change Request* (Sales › Products) → *Submit* → the MD approves and the price is applied.
  Untick *Changes Need Approval* on a price list to free it.

## Cash-flow forecast (ahps_cashflow 20.0.1.0.0, CD-07)
Accounting › Reporting › *Cash-Flow Forecast*: choose the start date and the horizon (weeks or months), *Compute Forecast*.
* Opening = balance of the bank / cash accounts and the outstanding receipts / payments accounts on the start date.
* Collections and payments = open customer invoices and supplier bills by due date (overdue items in the first period,
  unless unticked).
* *Cash-Flow Manual Inputs* (same menu): payroll, planned withdrawals, taxes … once or monthly.
* Each period shows opening, collections, payments, other in / out, net and closing (red when negative); the list icon
  and *All Details* show every amount.
