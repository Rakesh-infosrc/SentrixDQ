export type ImportTemplate = {
  id: string;
  title: string;
  description: string;
  yaml: string;
};

export const IMPORT_TEMPLATES: ImportTemplate[] = [
  {
    id: "completeness",
    title: "Completeness Rule",
    description: "Not-null check on a key column",
    yaml: `rules:
  - rule_name: Customer ID Completeness Check
    expectation: expect_column_values_to_not_be_null
    column: customer_id
    severity: HIGH
    weight: 10
`,
  },
  {
    id: "uniqueness",
    title: "Uniqueness Rule",
    description: "Unique values on an identifier column",
    yaml: `rules:
  - rule_name: Invoice ID Uniqueness Check
    expectation: expect_column_values_to_be_unique
    column: invoice_id
    severity: HIGH
    weight: 15
`,
  },
  {
    id: "datatype",
    title: "Data Type Rule",
    description: "Column type validation",
    yaml: `rules:
  - rule_name: Sales Amount Data Type Validation
    expectation: expect_column_values_to_be_of_type
    column: sales_amount
    kwargs:
      type_: FLOAT
    severity: MEDIUM
    weight: 10
`,
  },
  {
    id: "custom_sql",
    title: "Custom SQL Rule",
    description: "SQL-based consistency check",
    yaml: `rules:
  - rule_name: Revenue Consistency Validation
    expectation: QueryExpectations
    severity: CRITICAL
    weight: 20
    sql: |
      SELECT COUNT(*)
      FROM sales
      WHERE revenue < 0
`,
  },
];
