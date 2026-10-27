# SoarRPG Project Rules & Guidelines

These rules apply to all conversations and agents working in this repository:

1. **Memory Maintenance**:
   - Maintain `memory.md` in the project root.
   - At the beginning/end of every conversation or when user requirements change, update `memory.md` with a summary of user requests, decisions, and progress across all conversations.

2. **Product Management & Implementation Plans**:
   - All implementation plans, feature proposals, and architectural blueprints MUST be stored in the `product-management/` directory.

3. **Specifications Tracking**:
   - Maintain and update `Readme.md` in the project root as the source of truth for technical specifications, architecture diagrams, and operational guides as the project evolves.

4. **Cognitive Architecture Constraints**:
   - SOAR installation path: `C:\Users\genef\Documents\SOAR`.
   - SOAR integration is achieved via Python SML (`Python_sml_ClientInterface`).
   - Keep communication between RPG Maker (JavaScript) and Soar (Python SML) decoupled via the established pipe.
   - Do not add ad-hoc input links or cognitive functionality unless explicitly requested by the user.
