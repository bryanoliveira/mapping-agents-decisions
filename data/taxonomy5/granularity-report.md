# Granularity test — is a large decision one decision or several?

Every decision holding at least 2% of all work-attributions is tested. The test is not the work count: a genuine decision can be popular. It is whether the options are alternatives to each other, so taking one argues against taking another, or whether they answer different questions, so one work can hold several without contradiction.

Co-occurrence is the share of a decision's works holding more than one of its options. It is weak evidence of unity when low, because most works contribute one extraction and so cannot co-occur, and strong evidence of conflation when high. It is recorded as input to the judgement, not as the judgement.

## How is the agent's memory structured and bounded as history grows?

*Memory and Context Management — 933 works, 597 options, 6.2% of all attributions, co-occurrence 5.1%*

**Verdict: split.** The candidate sub-questions cover distinct engineering decisions such as the underlying data structure, the eviction/compression strategy, the retrieval mechanism, and the persistence infrastructure, which are independently configurable components of a memory system.

- **What is the fundamental data structure or architectural pattern used to organize the agent's memory?** — 153 options
- **How is memory bounded, compressed, or evicted as history grows?** — 121 options
- **How is memory retrieved or accessed?** — 45 options
- **What is the underlying storage technology or infrastructure used to persist memory?** — 29 options
- **How is memory managed across multiple agents, sessions, or episodes?** — 12 options

## How is the agent architecture structured to handle complex tasks?

*Agent Control Flow and Orchestration — 833 works, 337 options, 5.5% of all attributions, co-occurrence 11.9%*

**Verdict: split.** The candidate sub-questions cover distinct, orthogonal engineering decisions: the structural topology (single vs. multi-agent), the internal control loop (reasoning strategy), and the execution infrastructure (harness/environment) are independent choices that a builder makes separately. Additionally, several sub-questions (like 'primary objective' and 'domain application') are not architectural decisions at all and should be excluded.

- **What is the high-level structural topology of the agent system (e.g., single vs. multi-agent, hierarchical, or pipeline)?** — 189 options
- **What is the primary control flow or reasoning loop used by the agent to process tasks?** — 25 options
- **How is the agent's execution environment or 'harness' implemented?** — 8 options

## How is agent performance evaluated or benchmarked?

*Evaluation and Measurement — 676 works, 526 options, 4.5% of all attributions, co-occurrence 17.2%*

**Verdict: split.** The sub-questions distinguish between the measurement instruments (metrics, benchmarks), the experimental setup (frameworks, evaluators), and the analysis of results, which are independent engineering choices; for example, a system can use the same benchmark (e.g., SWE-bench) with different metrics (pass rate vs. code quality) or different evaluators (LLM judge vs. unit tests).

- **What specific quantitative metrics, statistical measures, or scoring functions are used to measure agent performance?** — 178 options
- **What specific benchmark datasets, test suites, or task environments are used to evaluate the agent?** — 93 options
- **What evaluation framework, methodology, or experimental design is used to structure the assessment?** — 65 options
- **Who or what acts as the evaluator, judge, or source of feedback for the agent's output?** — 24 options
- **How is the agent's performance compared against other methods, baselines, or fairness criteria?** — 18 options
- **What is the primary objective, success criterion, or operational outcome used to define success?** — 17 options
- **What automated testing, verification, monitoring, or quality assurance infrastructure is deployed to validate system behavior?** — 16 options
- **How are evaluation results analyzed to understand failures, errors, or system behavior?** — 12 options
- **How does the system handle iterative refinement, feedback loops, or dynamic self-improvement during evaluation?** — 9 options
- **How is the agent's security, robustness, or specific vulnerabilities evaluated?** — 3 options
- **How is the integrity, validity, or bias of the evaluation process controlled?** — 3 options

## How is the agent's reasoning or decision-making process structured, guided, or constrained?

*Planning and Reasoning — 571 works, 459 options, 3.8% of all attributions, co-occurrence 14.7%*

**Verdict: split.** The candidate sub-questions represent distinct engineering dimensions: the core reasoning algorithm (e.g., ReAct, CoT) is independent of the system architecture (e.g., single-agent vs. multi-agent), the training method (e.g., RLHF vs. SFT), and the external scaffolding (e.g., tool use, retrieval). A builder can choose a specific reasoning framework without determining the architectural topology or the safety constraints, meaning these decisions are made independently.

- **What specific algorithmic, computational, or representational framework drives the agent's reasoning, planning, or decision-making process?** — 84 options
- **What is the high-level architectural pattern, topology, or workflow structure used to organize the agent's execution and reasoning?** — 79 options
- **How is the agent trained, grounded, or adapted using data, execution, or optimization methods to shape its decision-making policy?** — 33 options
- **What governance, safety, or oversight mechanisms are applied to constrain, monitor, or align the agent's behavior with human expectations and domain requirements?** — 32 options
- **How does the agent retrieve, integrate, or utilize external information, data sources, or knowledge bases to inform its decisions?** — 26 options
- **What specific evaluation metrics, benchmarks, or objective functions are used to assess the agent's performance, integrity, or reasoning outcomes?** — 21 options
- **What methods are used to verify, critique, audit, or adversarially test the agent's reasoning, outputs, or decisions?** — 19 options
- **What external scaffolding, control layers, or orchestration strategies are used to manage resource allocation, task distribution, and system-level constraints?** — 18 options
- **How is the agent's reasoning process integrated with deterministic execution, logic, or specific domain procedural methodologies?** — 18 options
- **What simulation, world-modeling, or persona strategies are used to model environments or human-like interactions for reasoning and planning?** — 17 options
- **How is the high-level task decomposed or structured into sub-tasks or intermediate representations to guide execution?** — 16 options
- **What multi-agent collaboration, social, or debate-based interaction mechanisms are used to support or refine reasoning?** — 13 options
- **What iterative refinement, feedback loop, or self-improvement mechanisms are used to optimize the agent's output or policy during operation or training?** — 12 options
- **What is the primary modality, output format, or interaction strategy used for the agent's decision execution and external communication?** — 11 options
- **How are skills, tools, or capabilities packaged, accessed, and mediated through interfaces to support the agent's reasoning and action?** — 10 options
- **How are trajectories, execution paths, or histories managed, summarized, or replayed for context and optimization?** — 5 options
- **What method is used to select, rank, or determine the final output from multiple candidates?** — 3 options

## How is external knowledge structured, retrieved, and integrated to ground the agent's reasoning?

*Knowledge Integration and Representation — 444 works, 89 options, 3.0% of all attributions, co-occurrence 11.0%*

**Verdict: split.** The sub-questions cover distinct engineering layers: the mechanism of retrieval (search), the format of storage (representation), and the method of integration (prompting vs. fine-tuning vs. tools). A system can choose vector search for retrieval, store data in a graph, and integrate it via RAG prompting, making these independent decisions.

- **What is the primary mechanism for retrieving external knowledge?** — 28 options
- **How is the knowledge or action space structurally organized?** — 10 options
- **How is external knowledge represented or stored?** — 7 options
- **How are specialized non-LLM models or external tools integrated for reasoning or data access?** — 7 options
- **How is domain knowledge injected into the prompt or context window?** — 6 options
- **How are constraints, rules, or professional frameworks integrated to guide reasoning?** — 6 options
- **How is domain knowledge integrated into the model's parameters or weights?** — 5 options
- **What security or isolation mechanisms are used to manage knowledge and execution?** — 5 options
- **How is the fusion of different knowledge sources or modalities achieved?** — 4 options
- **How is shared state or memory managed across the system?** — 3 options
- **Is external knowledge used at all, or does the agent rely on internal/parametric knowledge?** — 3 options

## How is the complex task decomposed and assigned among agents?

*Agent Control Flow and Orchestration — 374 works, 221 options, 2.5% of all attributions, co-occurrence 9.4%*

**Verdict: split.** The candidate sub-questions cover distinct engineering decisions such as high-level architectural patterns (centralized vs. decentralized), specific task decomposition strategies, and role allocation, which are independent choices a builder makes. Additionally, many sub-questions (e.g., performance metrics, benchmarks, domain) are unrelated to the core question of task decomposition and assignment and should be excluded.

- **How is the task decomposed and assigned among agents?** — 55 options
- **What is the top-level architectural pattern for organizing agents (e.g., centralized vs. decentralized, single vs. multi-agent)?** — 30 options
- **What is the basis for decomposing the task or defining the workflow stages?** — 17 options
- **How are roles and responsibilities allocated among agents (static vs. dynamic)?** — 4 options
- **How are tasks or inputs partitioned and processed in parallel?** — 4 options
- **How are tasks dynamically routed or dispatched to specific agents or models?** — 2 options
- **What is the mechanism for inter-agent interaction and coordination?** — 3 options
