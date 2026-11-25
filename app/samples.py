"""Local issue fixtures, clearly identified separately from GitHub backlog."""

SAMPLES = {
    'DW-P01': {
        'title':'Báo cáo cam kết pilot kiểm thử',
        'body':'Dữ liệu mẫu cục bộ. Release R1 có test login đã review; automation PR đang chờ Validator. Bug cart chưa có xác nhận sửa. Coverage và deadline chưa được cung cấp. Báo việc đang chờ ai, blocker và action cần người phụ trách xác nhận; không suy ra đã hoàn thành release.',
    },
    'DW-A02': {
        'title': 'Nightly checkout fails on build 142',
        'body': 'Run 142, staging, Chromium. checkout.spec.ts: cart total expected 120, received 100. Run 141 passed on same commit, run 140 failed with timeout. Logs: assertion at checkout.spec.ts:42. Environment has intermittent payment API timeouts. Determine categories, group failures and evidence needed. Product bug has not been confirmed.',
    },
    'DW-A01': {
        'title': 'Automate approved login test TC-LOGIN-01',
        'body': 'Approved by Test Lead for automation. TC-LOGIN-01: registered user opens /login, fills email and password, submits form. Expect /dashboard and heading Dashboard. Use synthetic test user from environment fixture, never hard-code credentials. Form has labels Email and Password and button Sign in. Existing Playwright fixture page is available. Provide draft script, framework review and controlled locator maintenance guidance. Human runs it in sandbox.',
        'approved_testcase': True,
    },
    'DW-T01': {
        'title': 'Design tests for account password reset',
        'body': 'Requirement: registered users can reset their password. AC-01: requesting reset returns a generic confirmation for both existing and unknown emails. AC-02: reset link expires after 15 minutes. AC-03: token is single use. AC-04: valid password is at least 12 characters. Design positive, negative, boundary and regression cases, with synthetic data and mapping to AC IDs.',
    },
    'DW-T02': {
        'title': 'Standardize tester notes about cart total',
        'body': 'Staging build 142, Chrome 131 Windows 11. Test account synthetic shopper01. Start with empty cart, add 2 items priced 50 each, apply fixed 10 discount, refresh. Observed total changes to 100 after refresh. Expected total remains 90 according to AC-CART-02. Reproduced 3/3. Evidence log: cart calculation discount=10 before refresh, discount=0 after refresh. No screenshots supplied.',
    },
    'DW-M01': {
        'title': 'Test strategy for release R1 checkout',
        'body': 'Release R1 includes cart total (REQ-01), coupons (REQ-02), and payment callback (REQ-03). Risk register: monetary calculation high impact, duplicate callbacks high impact, coupon display medium. Historical defects: missing discount after refresh and callback processed twice. One week test window, 2 testers and 1 automation tester. Existing cases cover happy-path payment and cart sum, coupon expiry coverage unknown. Produce draft plan, risk priorities, coverage gaps and quality dashboard with unknown metrics explicit.',
    },
    'DW-L01': {
        'title': 'Triage cart defects and review test coverage',
        'body': 'Defect #31: cart loses discount after refresh, staging 142, reproduced 3/3. Defect #27: coupon amount disappears on reload, staging 141, same cart route. Defect #29: payment callback timeout, log gateway 504. Treat duplicates as candidates. TC-CART-01 checks total before refresh only. AC-CART-02 requires persistence after refresh. Execution: 12 passed, 2 failed, 1 blocked as of 2026-11-23T09:00:00Z. Produce triage proposal, TC review and daily summary. Test Lead decides severity and closure.',
    },
}
