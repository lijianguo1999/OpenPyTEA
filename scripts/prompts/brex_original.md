Extract the paper's complete end-to-end process route cases into an OpenPyTEA project.json.

INPUT PDF: {{pdf_name}}
The PDF selectable text follows with page markers. Use only information supported by this text.
Figures are not included in this text-only run. Do not infer information from unseen figures.

REQUIRED OUTPUT FILES in the current working directory:
1. project.json
2. missing_inputs.md

OpenPyTEA TEMPLATE JSON:
{{template_json}}

PAPER TEXT:
{{paper_text}}

RULES:
- Identify comparisons of complete routes from feedstock to final products or waste handling.
- Do not make a plant for each unit operation, module, individual equipment item, geography, year, or sensitivity point.
- If the paper reports families/counts but does not disclose each route member, represent only the supported route-family cases. Never fabricate the undisclosed combinations.
- Make one project plant for each supported complete-route comparison case/family. Name plants clearly and preserve route distinction in project description.
- project.json must use exactly the template's top-level keys and matching project, analysis, output, and plant-entry key structure. Keep analysis and output structures compatible with the template, but disable all automatic analyses and plant selections that would imply results are runnable.
- Keep missing source values as null or empty standard fields as appropriate. Do not invent assumptions, costs, equipment sizes, production rates, utility consumption, or prices.
- Populate equipment only when the paper reports equipment and sizing or cost basis that can be represented faithfully. Otherwise use an empty equipment array and explain the gap in missing_inputs.md.
- Use page markers as evidence. In missing_inputs.md, list the route, missing input, source status, and page/evidence when available. Also say text-only processing did not inspect figures and identify figure-dependent unknowns.
- Do not add custom keys to project.json. Put provenance, assumptions, uncertainties, and detailed missing-data notes in missing_inputs.md.
- Before finishing, parse project.json as JSON and compare its structure against the supplied template. Correct all shape errors.
- Do not modify any file other than project.json and missing_inputs.md in the current working directory.
