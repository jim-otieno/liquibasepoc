[Date]

The Editors-in-Chief
Journal of Systems and Software

Dear Editors,

Please consider the enclosed manuscript, "Lock-Free by Construction: Phase-Structured Expand-and-Contract Schema Migrations for Zero-Downtime Continuous Deployment", for publication as a regular research paper in the Journal of Systems and Software.

Database schema changes remain the step of continuous deployment that still causes failed requests during otherwise zero-downtime releases. Practitioners rely on the expand-and-contract pattern, but the evidence for it is mostly grey literature, and the closest studies either use bespoke tools or measure the database without the requests users see.

The paper contributes:

- a phase model for schema change with two checkable invariants, compatibility and lock safety, encoded as Liquibase changesets and enforced by a phase linter and a CI/CD pipeline;
- a pre-registered, randomised factorial experiment (1,080 runs on Amazon RDS for PostgreSQL under live traffic) that separates the two mechanisms by which schema changes fail requests, and shows that each safeguard removes one mechanism and not the other (39 of 42 confirmatory tests significant after Holm correction);
- a simple queue model that predicts lock-queue failures to within 1%, and practical design rules, including setting the lock timeout well below the request-path timeout;
- a mutation evaluation of the linter (all 146 injected unsafe defects detected, no false alarms) and an analytical three-year cost comparison with Oracle GoldenGate and Debezium.

The work fits the journal's scope in DevOps, continuous integration and deployment, and empirical software engineering. We would like the paper to take part in the JSS Open Science Initiative: the artefact, the raw measurements of every campaign, the analysis scripts and the pre-registration are openly available [replication package DOI; registration link].

The manuscript is original, has not been published, and is not under consideration elsewhere. All authors approve the submission. We declare no competing interests. As stated in the manuscript, generative AI was used in its preparation, and the authors take full responsibility for its content.

[Optional: suggested reviewers with expertise in schema evolution, continuous delivery or empirical software engineering, with no conflicts of interest.]

Yours sincerely,

Jim Otieno
[Affiliation]
[Email]
