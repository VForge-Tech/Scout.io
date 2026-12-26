/** Ids of the seeded chatbots; backend/scripts/seed_public_demo.py derives the same ones. */
export const DEMO_BOTS = {
  customers: '167f6e81-a1c4-53be-b30a-2b3439c90b6e',
  staff: 'e306b00d-8fc0-590f-a302-3f05a9cf98dc',
};

export const DEMO_QUESTIONS: Record<string, string[]> = {
  [DEMO_BOTS.customers]: [
    'What does express delivery cost, and where is it available?',
    'Can I return an opened water bottle?',
    'Which tent do you recommend for the monsoon?',
    'How many days of leave do employees get?',
  ],
  [DEMO_BOTS.staff]: [
    'How many unused leave days carry over to next year?',
    'What is the hotel limit in Pune?',
    'Can I take leave during the festival season?',
  ],
};
