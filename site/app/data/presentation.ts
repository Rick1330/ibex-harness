const diagrams = [
  ["Request", "Verify caller", "Retrieve", "Denied"],
  ["Candidate", "Compare", "Store", "Duplicate"],
  ["Memories", "Pack to fit", "Context", "Over budget"],
  ["Request", "Proxy", "Reply sent", "Pending"],
];
export function coverDiagram(index: number) {
  return (index > 0 && Number.isInteger(index) && diagrams.at(index - 1)) || diagrams[0];
}
function priority(title:string){
 if(/breaking|migration|upgrade/i.test(title))return 0
 if(/security/i.test(title))return 1
 if(/features/i.test(title))return 2
 return 3
}

export function sortSections<T extends { title: string }>(sections: T[]) {
  return [...sections].sort((a, b) => priority(a.title) - priority(b.title));
}
export const sectionIds = ['proxy', 'retrieval', 'ranking', 'writes', 'extraction', 'method', 'raw-data']
export function workloadHash(value: string) {
  return sectionIds.some(id => value === "#" + id) ? value : "";
}
