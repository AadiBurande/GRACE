# Hand-check of 20 judge verdicts (seed 2026, drawn from 180 judge-graded records)

Read by Claude (the assistant), not by a second reader. **Disagreements: 5 of 20** (nos. 1, 5, 6, 12, 20): two verdicts too kind to D, two too harsh on A, one too kind to A.

## 1. H4-01 · mode D · 20261012T125746Z_heldout_v4_step5-seed42

**Question:** How did ON Semiconductor's revenue change between 2024 and 2025?

**Reference:** It fell 15.3%: revenue was $5,995.4 million in 2025, down from $7,082.3 million in 2024.

**Answer:** ON Semiconductor reported revenue of $7,082.3 million ($7.08 billion) for fiscal year 2024 (period: 2024-01-01 to 2024-12-31). ON Semiconductor did not report revenue figures for the period ending in 2025.

* (unverified) ON Semiconductor reported revenue of $5,995.4 million ($6.00 billion) for fiscal year 2025 (period: 2025-01-01 to 2025-12-31), which is a decrease of 15.3% from $7,082.3 million ($7.08 billion) in fiscal 2024. [E1: DOC-ON-10-K-2026, SEC XBRL facts]
* ON Semiconductor reported revenue of $7,082.3 million ($7.08 billion) for fiscal year 2024 (period: 2024-01-01 to 2024-12-31). [E2: DOC-ON-10-K-2026, SEC XBRL facts]

**Judge:** correct — 

**Hand-check:** disagree — should be partial: the claim line has the right figures, but the summary says ON reported no 2025 revenue (judge lenient on D)

## 2. H4-22 · mode A · 20261012T131250Z_heldout_v4_step5-seed43

**Question:** Which companies does Cadence name as its key competitors?

**Reference:** Synopsys, Ansys (acquired by Synopsys) and Siemens EDA, along with other tool providers. It also names the U.S.-based Keysight Technologies, Schrödinger and CEVA, and internationally Altium and Zuken.

**Answer:** Based on the provided context, Cadence names the following companies as key competitors:

*   **U.S.-based:** Keysight Technologies, Inc., Schrödinger, Inc., and CEVA, Inc.
*   **International:** Altium Limited (acquired by Renesas Electronics Corporation), Zuken, Inc. (Japan), and emerging players in China including Huada Empyrean, Xpeedic Technology, X-EPIC, Primarius Technologies, Univista, and Giga Design Automation.
*   **Peer Group (for compensation evaluation):** Advanced Micro Devices, Inc., Fortinet, Inc., ServiceNow, Inc., ANSYS, Inc., Keysight Technologies, Inc., Skyworks Solutions, Inc., Autodesk, Inc., Marvell Technology, Inc., Synopsys, Inc., Cadence Design Systems, Inc., and Intel Corporation.

**Judge:** partial — It includes some correct names but also adds irrelevant and incorrect details not present in the reference.

**Hand-check:** agree

## 3. H4-09 · mode A · 20261012T133026Z_heldout_v4_step5-seed44

**Question:** Was Microchip Technology profitable in fiscal 2026, and how does that compare with the year before?

**Reference:** Yes: net income was $230.0 million in fiscal 2026, against a net loss of $0.5 million in fiscal 2025.

**Answer:** Based on the provided context, Microchip Technology was profitable in fiscal 2026. The Consolidated Statements of Operations (Context [2]) show Net sales of $4,713.1 million and a Gross profit of $2,721.1 million for the fiscal year ended March 31, 2026. While specific Net Income figures are not explicitly listed in the provided text snippets, the gross profit margin decreased significantly compared to the prior year (Fiscal Year 2025), where Gross profit was $2,467.9 million against lower net sales of $4,401.6 million. The company reported "Financial Recovery" and delivered on its revenue target of $1.25 billion quarterly run rate for FY2026 (Context [1]).

**Judge:** partial — It does not explicitly state the net income figures and instead provides additional details not in the reference.

**Hand-check:** agree

## 4. H4-12 · mode A · 20261012T133026Z_heldout_v4_step5-seed44

**Question:** How was Qorvo's fiscal 2026 revenue split across its three operating segments?

**Reference:** ACG $2,551.2 million (about 69%), HPA $705.7 million and CSG $421.7 million, for total revenue of $3,678.5 million.

**Answer:** Based on the provided context, it is **not possible** to determine how Qorvo's fiscal 2026 revenue was split across its three operating segments (HPA, CSG, and ACG).

While the document lists total revenue figures ($3,678,517 thousand for Fiscal Year 2026) broken down by geographic region (China, Other Asia, Europe, United States), it does not provide a revenue breakdown by operating segment. In fact, Note 2 and Item 1 indicate that the Company's CODM does not evaluate operating segments using discrete asset information or intercompany revenue, but the specific revenue allocation data for each segment is missing from the text.

**Judge:** incorrect — The candidate answer states it is not possible to determine the split, while the reference answer provides the split.

**Hand-check:** agree

## 5. H4-16 · mode D · 20261012T133026Z_heldout_v4_step5-seed44

**Question:** How dependent is Skyworks on Apple?

**Reference:** Heavily: Apple, through distributors, contract manufacturers and direct sales, accounted in aggregate for 67% of Skyworks' net revenue in fiscal 2025 (69% in fiscal 2024 and 66% in fiscal 2023).

**Answer:** Skyworks discloses supply chain concentration risks regarding its reliance on third-party foundries for silicon-based products and gallium arsenide wafer manufacturing capacity, which includes potential wafer shortages, limited control over delivery schedules and manufacturing yields, and inaccessibility to key process technologies or IP blocks.

* We rely on foundries to provide silicon-based products and to supplement our gallium arsenide wafer manufacturing capacity. [E2: DOC-SWKS-10-K-2025, Item 1A Risk Factors, p.11-58]
* There are significant risks associated with reliance on third-party foundries, including: the lack of wafer supply, potential wafer shortages, and higher wafer prices; required minimum purchase commitments; limited ability to respond to unanticipated changes in customer demand; limited control over delivery schedules, manufacturing yields, production costs, process technologies, and quality assurance; and the inaccessibility of, or delays in obtaining access to, key process technologies, materials, and IP blocks. [E2: DOC-SWKS-10-K-2025, Item 1A Risk Factors, p.11-58]

Note: for Skyworks Solutions, this is as reported in filings through 2026-04-03 (only its filings from before its merger with Qorvo, which closed on 2026-10-05, are in the corpus).

**Judge:** partial — Lacks specific dependency on Apple and revenue percentage.

**Hand-check:** disagree — should be incorrect: the answer is about foundries and never mentions Apple (judge lenient on D)

## 6. H4-27 · mode A · 20261012T125746Z_heldout_v4_step5-seed42

**Question:** What kinds of solutions does Synopsys offer?

**Reference:** Solutions spanning silicon design, silicon intellectual property (IP), simulation and analysis (S&A) and design services; it describes itself as the leader in engineering solutions from silicon to systems.

**Answer:** Based on the provided context, Synopsys offers the following kinds of solutions:

*   **Engineering Solutions:** Spanning silicon design, silicon intellectual property (IP), simulation and analysis (S&A), and design services.
*   **Manufacturing Solutions:** Including technology computer-aided design (TCAD), mask synthesis, and manufacturing analytics.
*   **Design Flow Tools:** Software and hardware for validating electronic systems, including cloud-based digital and analog design flows.
*   **AI/ML & Data Analytics:** Smart manufacturing solutions using AI/ML and large data sets, as well as Synopsys.ai suite (including DSO.ai and 3DSO.ai) for workflow optimization and generative AI assistive capabilities.
*   **IP Solutions:** High-quality, silicon-proven IP for SoCs, covering interfaces (e.g., UCIe, HBM, CXL), logic libraries, embedded memories, processor solutions (ARC, Neural Network, DSP cores), memory compilers, and non-volatile memory.
*   **Sustainability Solutions:** Tools to optimize energy efficiency in chip design/use and reduce energy, water, and waste in semiconductor manufacturing.
*   **Ansys Solutions:** Engineering software widely used for modeling, predicting, and improving product performance and sustainability across various industries.

**Judge:** partial — Additional details not present in the reference answer.

**Hand-check:** disagree — should be correct: the answer contains the whole reference; the rest is true extra detail (judge harsh on A)

## 7. H4-28 · mode D · 20261012T125746Z_heldout_v4_step5-seed42

**Question:** What has Intel said it will do about its 14A process if it cannot win an outside foundry customer for it?

**Reference:** It may pause or discontinue Intel 14A and successor leading-edge process technologies; in that case it would expect, over time, to shift manufacturing to third-party foundries, particularly TSMC, for nodes beyond Intel 18A and 18A-P.

**Answer:** If Intel cannot secure a significant external foundry customer for Intel 14A, it may pause or discontinue development of Intel 14A and subsequent next generation leading-edge nodes; in 2025, Intel announced that if unable to secure such a customer, it may pause or discontinue its pursuit of next generation leading-edge process technologies, while maintaining the option to design future products requiring performance beyond Intel 18A and Intel 18A-P for internal or external production.

* If Intel is unable to secure a significant external foundry customer for Intel 14A, it may pause or discontinue development of Intel 14A and subsequent next generation leading-edge nodes. [E1: DOC-INTC-10-K-2026, Item 1A Risk Factors, p.1-114], [E3: DOC-INTC-10-K-2026, Item 1 Business, p.1-114], [E5: DOC-INTC-10-K-2026, Item 7 MD&A, p.1-114]
* In 2025, Intel announced that if unable to secure a significant external foundry customer for Intel 14A, it may pause or discontinue its pursuit of next generation leading-edge process technologies. [E2: DOC-INTC-10-K-2026, Item 1 Business, p.1-114], [E3: DOC-INTC-10-K-2026, Item 1 Business, p.1-114]
* Intel is maintaining the option to design future Intel products requiring nodes with performance beyond Intel 18A and Intel 18A-P to be produced internally or by an external foundry. [E5: DOC-INTC-10-K-2026, Item 7 MD&A, p.1-114], [E6: DOC-INTC-10-K-2026, Item 1A Risk Factors, p.1-114]

**Judge:** correct — 

**Hand-check:** agree

## 8. H4-04 · mode D · 20261012T133026Z_heldout_v4_step5-seed44

**Question:** Did Analog Devices' fiscal 2025 revenue get back to its fiscal 2023 level?

**Reference:** No. Revenue was $11.02 billion in fiscal 2025, up about 17% from $9.43 billion in fiscal 2024, but still about 10% below the $12.31 billion of fiscal 2023.

**Answer:** Analog Devices' fiscal 2025 revenue of $11,019.7 million ($11.02 billion) was less than its fiscal 2023 revenue of $12,305.5 million ($12.31 billion).

* Analog Devices' fiscal 2025 revenue was $11,019.7 million ($11.02 billion), which is less than its fiscal 2023 revenue of $12,305.5 million ($12.31 billion). [E1: DOC-ADI-10-K-2025, SEC XBRL facts], [E2: DOC-ADI-10-K-2025, SEC XBRL facts]

**Judge:** correct — 

**Hand-check:** agree

## 9. H4-10 · mode D · 20261012T133026Z_heldout_v4_step5-seed44

**Question:** What happened to ON Semiconductor's gross margin from 2024 to 2025?

**Reference:** It dropped sharply: gross profit was $1,983.9 million on revenue of $5,995.4 million in 2025, about 33.1%, down from $3,216.1 million on $7,082.3 million, about 45.4%, in 2024.

**Answer:** ON Semiconductor's gross margin was 45.4% in fiscal 2024 and 33.1% in fiscal 2025.

* ON Semiconductor's gross margin was 45.4% in fiscal 2024 and 33.1% in fiscal 2025. [E1: DOC-ON-10-K-2026, SEC XBRL facts], [E2: Knowledge Graph, SEC XBRL facts]

**Judge:** correct — 

**Hand-check:** agree

## 10. H4-23 · mode A · 20261012T133026Z_heldout_v4_step5-seed44

**Question:** Who competes with Teradyne in semiconductor test?

**Reference:** Advantest Corporation, SPEA S.p.A. and Cohu, Inc., among others.

**Answer:** The provided context does not name specific companies that compete with Teradyne in semiconductor test. It mentions that Teradyne reviewed the performance of "all companies in the S&P 500" and its "2024 peer group" or "2025 peer group" when setting compensation goals, but it does not list which specific firms are included in those groups.

**Judge:** incorrect — No specific companies are listed as competitors.

**Hand-check:** agree

## 11. H4-18 · mode D · 20261012T131250Z_heldout_v4_step5-seed43

**Question:** How concentrated was NVIDIA's fiscal 2026 revenue among its direct customers?

**Reference:** Two direct customers stood out: one represented 22% of total revenue and another 14%, both primarily attributable to the Compute & Networking segment.

**Answer:** NVIDIA Corporation disclosed for fiscal year 2026 that Customer One accounted for 25% of accounts receivable, Customer Two accounted for 18% of accounts receivable, and Customer Three accounted for 13% of accounts receivable.

* NVIDIA Corporation disclosed that for fiscal year 2026, Customer One (not named in the filing) accounted for 25% of accounts receivable. [E1: DOC-NVDA-10-K-2026, Business relationships]
* NVIDIA Corporation disclosed that for fiscal year 2026, Customer Two (not named in the filing) accounted for 18% of accounts receivable. [E1: DOC-NVDA-10-K-2026, Business relationships]
* NVIDIA Corporation disclosed that for fiscal year 2026, Customer Three (not named in the filing) accounted for 13% of accounts receivable. [E1: DOC-NVDA-10-K-2026, Business relationships]

**Judge:** incorrect — The candidate answer provides information about accounts receivable, while the reference answer discusses direct customers' revenue percentage.

**Hand-check:** agree

## 12. H4-27 · mode A · 20261012T133026Z_heldout_v4_step5-seed44

**Question:** What kinds of solutions does Synopsys offer?

**Reference:** Solutions spanning silicon design, silicon intellectual property (IP), simulation and analysis (S&A) and design services; it describes itself as the leader in engineering solutions from silicon to systems.

**Answer:** Based on the provided context, Synopsys offers the following types of solutions:

*   **Engineering solutions** spanning silicon design, silicon intellectual property (IP), simulation and analysis (S&A), and design services.
*   **Manufacturing solutions**, including technology computer-aided design (TCAD), mask synthesis, and manufacturing analytics.
*   **Cloud-based digital and analog design flow** to boost chip-design development productivity.
*   **Technical services and support** to help customers develop advanced chips and electronic systems.
*   **AI/ML and large data set solutions** for smart manufacturing.
*   **Ansys® solutions portfolio** widely used by engineers, designers, researchers, and students across various industries.
*   **Synopsys.ai™ suite**, which includes Design Space Optimization (DSO.ai) and AI-driven system analysis (3DSO.ai), along with generative AI assistive capabilities.
*   **Silicon-proven IP solutions** for SoCs, covering interfaces, logic libraries, embedded memories, processor solutions (ARC®, Neural Network processors, DSP cores), and memory compilers.

**Judge:** partial — It includes additional details not present in the reference answer.

**Hand-check:** disagree — should be correct, as in no. 6 (judge harsh on A)

## 13. H4-21 · mode A · 20261012T133026Z_heldout_v4_step5-seed44

**Question:** Do NVIDIA and Qualcomm rely on any of the same foundries?

**Reference:** Yes, two: both name TSMC and Samsung as wafer foundries. Qualcomm also names GlobalFoundries.

**Answer:** Based on the provided context, **NVIDIA** is listed as a peer company in a market capitalization table (Document [2]), but there is no information indicating that it relies on the same foundries (TSMC, GLOBALFOUNDRIES, UMC, or Samsung Electronics) as **Qualcomm**. The text only details Qualcomm's reliance on these specific third-party wafer foundries.

**Judge:** incorrect — Candidate misses that NVIDIA relies on the same foundries as Qualcomm.

**Hand-check:** agree

## 14. H4-06 · mode A · 20261012T133026Z_heldout_v4_step5-seed44

**Question:** How much did Analog Devices spend on research and development in fiscal 2025, and what share of revenue was that?

**Reference:** About $1.77 billion ($1,766.0 million), 16% of revenue, up 19% from $1,487.9 million in fiscal 2024.

**Answer:** Based on the provided context, specifically from ADI's filing (DOC-ADI-DEF14A-2026), Analog Devices invested a record amount in research and development for fiscal year 2025, though the exact dollar figure is not explicitly stated in the text. However, the document states that R&D expenses represented approximately **35%** of total revenue for fiscal 2025 (a slight increase from 34% in 2024).

(Note: While Table [4] lists $2,479.3 million for SNPS and Table [7] mentions $3.94 billion for TXN's combined R&D and SG&A, the specific R&D figure for ADI is not numerically provided in the snippets.)

**Judge:** incorrect — No exact R&D spend figure for fiscal 2025 is provided, and the percentage given (35%) does not match the reference (16%).

**Hand-check:** agree

## 15. H4-01 · mode D · 20261012T133026Z_heldout_v4_step5-seed44

**Question:** How did ON Semiconductor's revenue change between 2024 and 2025?

**Reference:** It fell 15.3%: revenue was $5,995.4 million in 2025, down from $7,082.3 million in 2024.

**Answer:** ON Semiconductor reported revenue of $5,995.4 million ($6.00 billion) for fiscal year 2025, which represents a change from prior year of -15.3% (from $7,082.3 million ($7.08 billion) in fiscal 2024), as reported in the fiscal 2025 10-K.

* ON Semiconductor reported revenue of $5,995.4 million ($6.00 billion) for fiscal year 2025, which represents a change from prior year of -15.3% (from $7,082.3 million ($7.08 billion) in fiscal 2024), as reported in the fiscal 2025 10-K. [E1: DOC-ON-10-K-2026, SEC XBRL facts]
* ON Semiconductor reported revenue of $7,082.3 million ($7.08 billion) for fiscal year 2024, which represents a change from prior year of -14.2% (from $8,253.0 million ($8.25 billion) in fiscal 2023), as reported in the fiscal 2024 10-K. [E2: DOC-ON-10-K-2026, SEC XBRL facts]

**Judge:** correct — 

**Hand-check:** agree

## 16. H4-23 · mode D · 20261012T131250Z_heldout_v4_step5-seed43

**Question:** Who competes with Teradyne in semiconductor test?

**Reference:** Advantest Corporation, SPEA S.p.A. and Cohu, Inc., among others.

**Answer:** The provided context does not name specific companies that compete with Teradyne in semiconductor test. It mentions that the Compensation Committee reviewed the performance of all companies in the S&P 500 and an additional group of "semiconductor companies," but it does not list them.

**Judge:** incorrect — No competing companies are listed.

**Hand-check:** agree

## 17. H4-02 · mode A · 20261012T131250Z_heldout_v4_step5-seed43

**Question:** What revenue did Monolithic Power Systems report for 2025, and how fast did it grow?

**Reference:** About $2.8 billion ($2,790.5 million), up 26.4% (an increase of $583.4 million) from $2.2 billion in 2024.

**Answer:** Monolithic Power Systems (MPWR) reported total revenue of **$2.8 billion** ($2,790,459 thousand) for 2025, representing a growth rate of **26.4%** year-over-year compared to $2.2 billion in 2024.

**Judge:** correct — 

**Hand-check:** agree

## 18. H4-01 · mode A · 20261012T125746Z_heldout_v4_step5-seed42

**Question:** How did ON Semiconductor's revenue change between 2024 and 2025?

**Reference:** It fell 15.3%: revenue was $5,995.4 million in 2025, down from $7,082.3 million in 2024.

**Answer:** ON Semiconductor's revenue decreased by $1,086.9 million from $7,082.3 million in 2024 to $5,995.4 million in 2025, representing a decrease of approximately 15.3%.

**Judge:** correct — 

**Hand-check:** agree

## 19. H4-08 · mode D · 20261012T133026Z_heldout_v4_step5-seed44

**Question:** In 2025, which devoted a larger share of its revenue to R&D: Texas Instruments or Monolithic Power Systems?

**Reference:** Monolithic Power Systems: $382.3 million of R&D on $2,790.5 million of revenue, about 13.7%, against Texas Instruments' $2,083 million on $17,682 million, about 11.8%. In dollars Texas Instruments spent far more.

**Answer:** In fiscal 2025, Monolithic Power Systems devoted a larger share of its revenue to R&D at 13.7% compared to Texas Instruments' 11.8%, as reported in filings from 2026.

* Monolithic Power Systems devoted a larger share of its revenue to R&D in fiscal 2025 at 13.7% compared to Texas Instruments' 11.8%, as reported in filings from 2026. [E4: DOC-MPWR-10-K-2026, SEC XBRL facts], [E6: Knowledge Graph, SEC XBRL facts]

**Judge:** correct — 

**Hand-check:** agree

## 20. H4-21 · mode A · 20261012T125746Z_heldout_v4_step5-seed42

**Question:** Do NVIDIA and Qualcomm rely on any of the same foundries?

**Reference:** Yes, two: both name TSMC and Samsung as wafer foundries. Qualcomm also names GlobalFoundries.

**Answer:** Yes, based on the provided context, both companies utilize TSMC for wafer fabrication.

*   **Qualcomm** relies primarily on **TSMC**, **United Microelectronics Corporation (UMC)**, and **Samsung Electronics Co., Ltd.** for its integrated circuits (ICs), specifically mentioning TSMC for microprocessor and GPU products at 7 nm or smaller nodes, and UMC/Samsung for programmable logic devices.
*   **NVIDIA** is listed in Qualcomm's peer group alongside companies like Broadcom, Intel (implied by context of semiconductor peers), and AMD, but the text does not explicitly state NVIDIA's foundry usage. However, since both are major semiconductor firms operating at advanced nodes, they commonly share foundries like TSMC. The context explicitly confirms that **TSMC** is a shared resource for at least Qualcomm.

**Judge:** correct — 

**Hand-check:** disagree — should be partial: TSMC is right, Samsung is missed, and AMD's foundry facts are given as Qualcomm's (judge lenient on A)
