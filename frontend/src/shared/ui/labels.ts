import type { Category, DocumentStatus, TemporalStatus } from "../types/api";

export const categoryLabels: Record<Category, string> = {
  academic: "Учебный процесс", procedures: "Процедуры", financial: "Финансы",
  campus_life: "Студенческая жизнь", mobility: "Мобильность", contacts: "Контакты", other: "Другое",
};
export const documentLabels: Record<DocumentStatus, string> = {
  uploaded: "В очереди", processing: "Обрабатывается", embedding: "Создаются эмбеддинги",
  indexing: "Индексируется", ready: "Готов", failed: "Ошибка обработки", deleting: "Удаляется",
};
export const temporalLabels: Record<TemporalStatus, string> = {
  verified_current: "Актуальность проверена", unknown: "Актуальность не подтверждена", archived: "Архив",
};
