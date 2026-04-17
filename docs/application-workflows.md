# LinkedIn Job Application Workflows

Documented via MCP browser debugging on 2026-04-15.

## LinkedIn Apply Button Variants

On the LinkedIn job detail page, the Apply element can be:

1. **`<button>` with `aria-label="Apply to [Job] on company website"`** — External apply via button click. Opens new tab.
2. **`<a>` with `aria-label="Apply on company website"`** — External apply via link. Opens new tab directly to ATS.
3. **`<button>` with `aria-label="Easy Apply to [Job] at [Company]"`** — LinkedIn Easy Apply. Opens modal dialog.

### Selector Strategy
```
button[aria-label*="Apply to"][aria-label*="company website"]  → External (button)
a[aria-label="Apply on company website"]                        → External (link)
button[aria-label*="Easy Apply to"]                             → Easy Apply
```

## Workflow A: LinkedIn → Phenom Careers Page → Workday

**Example:** Family Dollar, Dollar Tree
**Flow:**
1. LinkedIn: Click `button[aria-label*="Apply to"][aria-label*="company website"]`
2. New tab opens: Phenom careers page (careers.familydollar.com, careers.dollartree.com)
3. Phenom page: Cookie banner → Dismiss → Click `button "Apply Now"`
4. New tab opens: Workday (dollartree.wd5.myworkdayjobs.com)
5. Workday: "Start Your Application" page with 3 buttons:
   - "Autofill with Resume"
   - "Apply Manually" ← click this
   - "Use My Last Application"
6. Workday: "Create Account" page (7-step process):
   - Step 1: Create Account/Sign In (email, password, verify password, checkbox)
   - Step 2: My Information
   - Step 3: My Experience
   - Step 4: Application Questions
   - Step 5: Voluntary Disclosures
   - Step 6: Take Assessment
   - Step 7: Review

**Key selectors:**
- Phenom Apply: `button:has-text("Apply Now")`
- Workday Apply Manually: `button:has-text("Apply Manually")`
- Workday Create Account: `heading "Create Account"`, `textbox "Email Address"`, `textbox "Password"`, `textbox "Verify New Password"`, `checkbox "I agree..."`, `button "Create Account"`
- Workday Sign In (existing): `button "Sign In"` (last one = "Already have an account?")

## Workflow B: LinkedIn → Direct Workday

**Example:** ASM Global / Legends
**Flow:**
1. LinkedIn: Click `a[aria-label="Apply on company website"]` (link, not button)
2. New tab opens: Workday job page directly (asmglobal.wd1.myworkdayjobs.com)
3. Workday: Cookie banner → Dismiss → Click `button "Apply"`
4. Workday: Dialog "Start Your Application" (same as Workflow A step 5)
5. Same Create Account / Sign In flow as Workflow A

**Key difference from A:** No intermediate Phenom page. LinkedIn links directly to Workday.

## Workflow C: LinkedIn → Custom Careers Page → Paradox AI Chatbot

**Example:** Victra (Verizon retailer)
**Flow:**
1. LinkedIn: Click `a[aria-label="Apply on company website"]`
2. New tab opens: Custom careers page (careers.victra.com)
3. Careers page: Has `link "Apply for [Job] (opens in new tab)"` → goes to olivia.paradox.ai
4. Paradox: AI chatbot-based application (conversational UI)

**Key difference:** Not a traditional form. Chatbot-driven. Hard to automate with form filling.
**Strategy:** Open the page, prompt user to complete manually.

## Workflow D: LinkedIn → Fountain (Direct Form)

**Example:** Aimbridge Hospitality (Sleep Inn)
**Flow:**
1. LinkedIn: Click `a[aria-label="Apply on company website"]`
2. New tab opens: Fountain application page (aimbridge.fountain.com)
3. Fountain: Form fields directly on page:
   - First Name (`#firstname`)
   - Last Name (`#lastname`)
   - Email (`#email`)
   - Phone (`#phone`)
   - SMS consent checkbox
   - Call consent checkbox
4. Click "Continue" → multi-step form continues
5. Protected by Cloudflare Turnstile (not CAPTCHA, but similar)

**Key difference:** No account creation. Simple form. Fields have standard IDs.

## Workflow E: LinkedIn Easy Apply (Modal)

**Example:** Any job with "Easy Apply" badge
**Flow:**
1. LinkedIn: Click `button[aria-label*="Easy Apply to"]`
2. Modal dialog opens: "Apply to [Company]"
3. Step 1: Contact info (email combobox, phone country code combobox, phone number textbox)
4. Click "Next" → Step 2: Resume upload
5. Click "Next" → Step 3: Additional questions (varies by job)
6. Click "Review" → Step 4: Review
7. Click "Submit application"

**Key selectors:**
- Easy Apply button: `button[aria-label*="Easy Apply to"]`
- Modal: `dialog "Apply to [Company]"`
- Next: `button "Continue to next step"` (text: "Next")
- Submit: `button:has-text("Submit application")`
- Dismiss: `button "Dismiss"`

## Summary of ATS Platforms Encountered

| Platform | Domain Pattern | Account Required | Form Type |
|----------|---------------|-----------------|-----------|
| Workday | `*.wd*.myworkdayjobs.com` | Yes (Create/Sign In) | Multi-step |
| Phenom | `careers.*.com` (intermediate) | No (redirects to ATS) | Redirect |
| Fountain | `*.fountain.com` | No | Simple form |
| Paradox | `olivia.paradox.ai` | No | Chatbot |
| LinkedIn Easy Apply | N/A (modal) | No | Multi-step modal |
