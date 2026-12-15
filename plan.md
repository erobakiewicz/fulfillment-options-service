

## NOTE: This file contains my initial pre-plan and pre build notes and "raw" inital analysis of the implementation. I decided to include it in repository for review of the thought process purposes. It contains possible errors and discrepancies and it doesn't reflect 100% the final implementation.

## Main goal

Create a small API service that evaluate which fulfillment (delivery) methods are avaiable for carts.
Two main funtionalities are: API endpoint EvaluateFulfillmentOptions which returns cart fulfullment methods (available and non available for a specific cart) and integration with external API 'Product Capability API' for products availabilty and properties evaluation.

## Requirements

### Functional

Fulfillment method evaluation (main functionality) - determin which methods are available to fulfull a specific cart based on market, country of delivery, cart content (products). Secondary goal is to determin which methods are unavailable and why.

Cart processing evaluation - determin if cart is processable at all if any product has property avaiable=false the cart is not processable thus
delivery is not possible.

Build fulfillment available and non available methods lists - based on 'Product Capability API' response data and business rules asses what methods are available and which are not available. A list of available methods can contain none, any or all fullfilmet methods. A list of non available methods can contain none, any or all fullfilment methods. Response should contain both lists: available an non available (with reasons for unaviailablity).
Fulfillment methods:
- STANDARD - available when all products are in stock
- EXPRESS - 1) if market is equal to `ALPHA` or `BETA`  2) all products have expressEligible = true
- LOCKER -  1) all products have lockerEligible = true 2) all products do NOT have shippingClass = BULKY 3) total cart items is less or equal to 4


CorrelationID and tracing - API should accept and propagete in the system correlation id for tracing and monitoring.

Idempotency key - request deduplication should be handled via Idempotency-Key header which should be cached and validated for duplicates (ok, 200 response) and false duplicates (the same idempodency key different payload, conflict 409).

Dependency 'Product Capability API' failure behavior - define how product capability service handles failure: timeout, invalid response, technical error.

### Non functional

Python version more or equal to 3.11.

Separation of application layers - separate API, core logic and integration ('Product Capability API' ) layers.

Input validation and consistant error handling - request payloads should be validated. Any occuring errors should be returned in consistant manner.

Offline integration mock - 'Product Capability API' shouldn't make any real internet calls. 'Product Capability API' responses valid or invalid should be mocked.


## API design EvaluateFulfillmentOptions

Main functional criteria for validation of fulfillment methods:
Cart / delivery properties:
    - a number of products in cart
    - a market
    - a country of delivery
Product properties:
 - type (id)
 - size / shape
 - quantity
 - availibity (stock)
 - express delivery eligible
 - locker delivery eligible

Product list has to be validated in Product Capability API service for market, destination coutnry and iteration per product. The result of the evaluation is based on business rules applied to cart properties and aggragated product properties.

Aggregation of product properties - all or nothing logic -  is done through iteration over all products in the cart and validation of ALL of them against business criteria for fulfillment types. If ANY product do not meet given criteria the cart do no meet that criteria e.g. if any product is not in stock then cart cannot be processed, if any product is not eligible for express delivery cart is not eligibile for express delivery.

### REQUEST example

{
   "market":"ALPHA", 
   "destinationCountry":"DE",
   "items":[
      {
         "productId":"P-100",
         "quantity":2
      },
      {
         "productId":"P-200",
         "quantity":1
      }
   ]
}


### RESPONSE example

{
   "processable":true,
   "availableMethods":[
      "”standard”",
      "express"
   ],
   "unavailableMethods": [ {
"method": “locker”, 
"reason": “More than 4 items in cart.”},
]

}

## Architectual decisions

### TDD
Implementation should be divided in phases and each phase should be developed in two stages: red and green for testing. Red meaning we have all required tests failing(no code implemented) and green meaning we have all required tests passing (code implemented).

Do not implement DDD - to much overhead and boiler plate code to define repositories, ports adapters, infrastructure for one endpoint with probably one domain. We will use minimalistic DDD version with domain boudries defined and any externalities comunicating via DTOs or being used as adapters (e.g. adapter for external API).

### SDD
An initial plan should be refined through iterations with AI agent in a planning mode. The result should be not only divided into stages plan but also guardrails and technical limitations for how it should be implemented including: SPEC.md, AGENTS.md, ADR.md and AI_USAGE.md.

### Separation of HTTP, domain logic and Aapters

We will have three separate layers of our application: HTTP, domain logic and adapters. The domains should not leak into eachother for comunication we use: DTOs, dataclasses (frozen).


  [ HTTP / API ]  HTTP processing, validation, pharsing
          │
          ▼
  [ Pure Domain ]     Domain logic, fulfillment service
          ▲
          │ 
  [ External Adapter ] Adapter for external API calls


## 'Product Capability API' service design

Product Capability API service should work per cart not per product. The service end result is an evaluation of the whole cart fulfillment options. It should take as an argument EvaluateFulfillmentOptions request DTO and call external product Capability API to process response:
1) if any requested products are missing from response
2) if any product is not in stock thus whole cart should be rejected
3) if all product in stock STANDARD method granted
4) if other fulfillment mehtods are available using business rules against cart properties and aggrageted cart items/products properties
5) return Product Capability API service DTO with data: processable: bool, available methods: list[methods], unavailable methods: list[methods]

### Product Capability API request 

{
   "market":"ALFA",
   "deliveryCountry":"DE",
   "items":[
      {
         "productId: "P-100", 
        "quantity": 3 
    },
    {
        ""productId":"P-200",
         "quantity":1
      }
   ]
}


### Product Capability API response

{
   "productId":"P-100",
   "available":true,
   "expressEligible":true,
   "lockerEligible":false,
   "shippingClass":"BULKY"
}


## Testing strategy

Test driven development for each phase of the implementation the tests are written first and the code second.

Testing piramid tests run from unit tets testing isolated functionalities to integration tests for interlayer logic integration and API testing with 90% required covrage. 

API schema validation ensures that real API shape and Open API schema are not driffting appart.

Quality check with ruff for lints, security and code complexity.

CI pipline run on github actions and possible to run locally for development.