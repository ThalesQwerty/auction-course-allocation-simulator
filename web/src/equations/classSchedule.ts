/** O horário de cada turma — o espelho de `equations.class_schedule` */
import type { DisciplineInput } from "../types";

export function schedulePressure(
  disciplines: DisciplineInput[],
  slots: number
): number[] {
  const total = Math.max(slots, 1);
  const load = Array.from({ length: total }, () => 0);
  let seen = 0;
  for (const discipline of disciplines) {
    for (let index = 0; index < discipline.classes; index += 1) {
      load[seen % total] += 1;
      seen += 1;
    }
  }
  return load;
}

/** hor(X) — os horários em que cada disciplina oferta turma */
export function scheduleSets(
  disciplines: DisciplineInput[],
  slots: number
): Map<string, number[]> {
  const total = Math.max(slots, 1);
  const sets = new Map<string, number[]>();
  let seen = 0;
  for (const discipline of disciplines) {
    const horarios = new Set<number>();
    for (let index = 0; index < discipline.classes; index += 1) {
      horarios.add(seen % total);
      seen += 1;
    }
    sets.set(discipline.name, [...horarios].sort((a, b) => a - b));
  }
  return sets;
}

/** Os grupos de obrigatórias de um mesmo nível que coincidem em hor(X) */
export function coincidentScheduleSets(
  disciplines: DisciplineInput[],
  slots: number,
  levels: Record<string, number>
): string[][] {
  const sets = scheduleSets(disciplines, slots);
  const grupos = new Map<string, string[]>();
  for (const discipline of disciplines) {
    if (discipline.elective) continue;
    const chave = `${levels[discipline.name]}|${sets.get(discipline.name)!.join(",")}`;
    grupos.set(chave, [...(grupos.get(chave) ?? []), discipline.name]);
  }
  return [...grupos.values()].filter((nomes) => nomes.length > 1);
}
