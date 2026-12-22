/**
 * The creator of this open-source platform. It is fixed in the code on purpose and is added to the page's search-engine data
 * (JSON-LD) so search engines can tie the software to its author. index.html carries the same values: keep both in step.
 * A small visible footer line uses it too, and an operator can switch that line off in Brand configuration.
 * Forks are free to replace these values (MIT licence: keep the copyright notice in LICENSE).
 */
export const AUTHOR = {
  name: "Ayyan Saddiqui",
  github: "https://github.com/Ayyan420",
  linkedin: "https://www.linkedin.com/in/ayyan-saddiqui-211547204/",
  repo: "https://github.com/Ayyan420/runcify",
} as const;

/** schema.org Person for JSON-LD. */
export const authorPerson = () => ({
  "@type": "Person",
  name: AUTHOR.name,
  sameAs: [AUTHOR.github, AUTHOR.linkedin],
});
