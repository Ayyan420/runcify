/**
 * The creator of this open-source platform. It is fixed in the code on purpose and is only added to the page's search-engine data
 * (JSON-LD, invisible to visitors) so search engines can tie the software to its author. Nothing here is shown on the page.
 * index.html carries the same values for crawlers that do not run scripts: keep both in step.
 * Forks are free to replace these values (MIT licence: keep the copyright notice in LICENSE).
 */
export const AUTHOR = {
  name: "Ayyan Saddiqui",
  email: "ayyansaddiqui420@gmail.com",
  github: "https://github.com/Ayyan420",
  linkedin: "https://www.linkedin.com/in/ayyan-saddiqui-211547204/",
} as const;

/** schema.org Person for JSON-LD. */
export const authorPerson = () => ({
  "@type": "Person",
  name: AUTHOR.name,
  email: AUTHOR.email,
  sameAs: [AUTHOR.github, AUTHOR.linkedin],
});
