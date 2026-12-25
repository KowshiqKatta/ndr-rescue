# Outbound voice: explicitly armed sandbox demonstration

The existing one-reminder-and-handoff flow is unchanged while voice is disabled.
Do not call the phone numbers in the provided dataset. Use a number you own
and have verified/opted into the provider's trial; it must only be used for the
single synthetic shipment selected for the demo.

1. Create a Twilio Voice trial if available, verify your own recipient, and place
   a test call from the console first. Some countries/accounts restrict trials.
   Do not pay unless you choose to. Ref:
   https://www.twilio.com/docs/usage/trials/try-out-voice
2. Find the Account SID, Auth Token, trial From number and verified To number.
   Put them **privately** in the Railway service variables, not GitHub/chat.
3. Create a fresh test NDR and record its AWB. Configure the following
   variables; use your own values, not any example or seed customer number:
   - VOICE_MODE=twilio
   - VOICE_TEST_AWB=<fresh synthetic AWB>
   - VOICE_TEST_TO=<your verified opted-in E.164 number>
   - TWILIO_ACCOUNT_SID=<your private account SID>
   - TWILIO_AUTH_TOKEN=<your private auth token>
   - TWILIO_FROM=<your trial caller number in E.164>
   - VOICE_INSTRUCTIONS=trial_template
   - REMINDER_AFTER_MINUTES=1 and HANDOFF_AFTER_MINUTES=1 for the demonstration.
4. Apply Railway changes, start the fresh shipment in dashboard if it hasn't
   started automatically, and do not reply. Watch Reminder sent, Human takeover,
   Voice call requested and Voice call accepted in its shipment timeline.
5. Answer your own phone. Confirm the call status in Twilio voice logs.
   An accepted call isn't necessarily answered. Twilio's newer trial permits
   only certain preconfigured templates; trial_template uses its TTS sample.
   If your account permits custom inline TwiML, delivery_message uses a generic
   delivery support message without personal information.
6. Disable VOICE_MODE (or clear the explicit AWB) after the demonstration and
   restore both timers to their normal values. Leave the integration code
   present for reviewers, not arbitrary real calling.

The official create-call API is https://www.twilio.com/docs/voice/api/call-resource .
Voice expenses are separate from OpenAI and Railway usage; inspect the provider.

## Live verification (25 December 2026)

The deployed reminder worker triggered its armed test shipment after the one
reminder and human handoff. The timeline showed `VOICE_CALL_REQUESTED` and
`VOICE_CALL_ACCEPTED` (queued), and the developer confirmed that their verified
phone rang. The developer declined the call; audio playback and completed call
status were not verified. See [evaluation evidence](EVALUATION.md).
