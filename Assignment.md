Analytics Engineer Assignment

Assume a platform is using both Amplitude and RudderStack for aspects of product analytics. However, we find that Amplitude is both expensive and inflexible, with difficulty joining product analytics with other operational data being a major pain point. We also want to use AI agents to self-serve analytics to GTM, engineering and product and we want to reconsider what tooling and setup we need to best achieve this. Propose an architecture that lets us retire Amplitude, keeping the product analytics capabilities the company needs and also widening the information which can be tied together to include other forms of operational data.

We expect you to use Coding Agents to help you with this but you own the decisions. Prepare a short design overview and build a prototype that demonstrates your approach, using whatever tools and setup you prefer. State your assumptions and questions for us. Identify the checks needed before committing to a design. Use estimates where information is missing and show how you arrived at them.

What to cover





Requirements and scope. Identify what each tool does today, which capabilities need replacing and which we could retire. Explain how people and their agents would get reliable answers in your proposed setup.



Alternatives. Compare managed services, self-hosted options etc. Explain why you chose your approach and what you give up. If you choose self-hosting, account for who will run it.



Example metrics. Show your prototype answering three questions end to end, from raw events to an answer an agent could give: weekly active users, a funnel from signup to first key action to paid, and another of your own choosing. State how you define each one, including what counts as active and how you match anonymous and signed-in users, and how you would check the numbers are right. Simulate whatever synthetic data you need.



Ongoing ownership. Cover data quality and monitoring, schema or event changes, and sensitive-data access. Describe the main failure risks and how you would detect them.

Interview discussion

We’ll use your design and prototype as the basis for a technical discussion. We’ll challenge your assumptions and rejected alternatives, then test your reasoning as requirements change.

To pass, you should understand everything you propose and be able to defend your choices. We’ll also look at whether you recognize weak points and can revise your approach when new information warrants it. You’re welcome to use AI agents to prepare; you remain responsible for understanding the result.