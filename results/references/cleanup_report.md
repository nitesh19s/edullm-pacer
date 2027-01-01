# Reference Cleanup — Paper 1 (PACER_Paper1_SUBMISSION_FINAL.docx)
Date: 2027-01-01

## Final count: 57 valid references (out of 67 entries)

## 3 References FIXED (wrong DOI/title corrected)
| # | Corrected title | DOI |
|---|---|---|
| [14] | Swacha & Gracel (2025). RAG Chatbots for Education: A Survey | 10.3390/app15084234 |
| [40] | Sharma et al. (2025). OG-RAG: Ontology-grounded RAG | 10.18653/v1/2025.emnlp-main.1674 |
| [53] | Xu et al. (2025). MEGA-RAG: multi-evidence guided aggregation | 10.3389/fpubh.2025.1635381 |

## 10 References REMOVED (not found in OpenAlex or arXiv)
| # | Original title | Reason |
|---|---|---|
| [2] | "Does chunking strategy affect RAG performance?" Qu et al. | Wrong title — real paper is [59] "Is Semantic Chunking Worth the Computational Cost?" |
| [5] | "Recursive semantic chunking" Latif, Singh, Merola | Not found in any database |
| [15] | "MARK: Hybrid retrieval for educational RAG" Lian | Not found |
| [17] | "KA-RAG: Knowledge-augmented RAG" Li et al. | Not found |
| [21] | "Trustworthy RAG for higher education" Alakrot et al. | Not found |
| [22] | "FAISS-Ollama for curriculum-aligned SQL" Alabdulatif et al. | Not found |
| [29] | "MRBench: Multilingual RAG benchmark" Maurya et al. | Not found |
| [38] | "Knowledge graph-augmented LLMs for textbook QA" He et al. | Not found |
| [50] | "Comparing RAG on educational mathematics" Nayab et al. | Not found |
| [51] | "Expert and learner evaluations for pedagogical quality" Han et al. | Not found |

## In-text citation fixes — COMPLETED (2027-01-01, commit 02479b2)

All 10 removed references have been cleared from the manuscript body:

| Citation | Paragraphs affected | Action taken |
|---|---|---|
| [2] | 13, 29, 31, 107 | Replaced with [59] (Qu et al., correct title/DOI) |
| [5] | 29 | Citation marker removed; LangChain descriptive sentence kept uncited |
| [15] | 33 | Full sentence ("MARK applies hybrid BM25-dense retrieval…") removed |
| [17] | 33 | Full sentence ("KA-RAG combines knowledge graphs…") removed |
| [21] | Reference list only | No body occurrence — no action needed |
| [22] | Reference list only | No body occurrence — no action needed |
| [29] | 34 | Full sentence ("Maurya et al. benchmark LLMs as mathematics tutors…") removed |
| [38] | Reference list only | No body occurrence — no action needed |
| [50] | Reference list only | No body occurrence — no action needed |
| [51] | Reference list only | No body occurrence — no action needed |

The 10 REMOVED entries remain in the reference list marked `[REMOVED — could not be verified…]`.
Remove these entries entirely (and renumber) before final journal submission.
