"""Answer checks name what to fix, and uncited fields may only reuse numbers from retrieved evidence."""
from django.test import TestCase
from assistant.models import AgentEvidence
from assistant.agent import service
from assistant.agent.registry import execute
from assistant.agent.snapshots import digest
from assistant.agent.answer import validate_answer
from assistant.agent import tests as agent_fixture


class AnswerFeedbackTests(TestCase):
    setUp = agent_fixture.AgentRunTest.setUp
    submit = agent_fixture.AgentRunTest.submit

    def run_with_measurements(self):
        row = self.submit(event_context='')
        service.initialize(row)
        payload = execute('get_measurements', {'point_id': self.point.pk, 'start_index': 110, 'count': 3}, self.context)
        trace = service.step(row, 'tool', tool_name='get_measurements')
        AgentEvidence.objects.create(step=trace, payload=payload, sha256=digest(payload))
        return row, trace, payload

    def answer(self, trace, text='读数见证据。', citations=None, checks=(), limitations=('历史回放数据含人工合成故障。',)):
        return {'summary': '记录需人工核对。', 'observations': [{'text': text, 'citations': citations or [{'step': trace.index, 'path': 'data.observations[0].value'}]}],
                'possible_causes': [], 'checks': list(checks), 'limitations': list(limitations), 'pending_actions': []}

    def test_number_from_evidence_allowed_in_checks(self):
        row, trace, payload = self.run_with_measurements()
        index = payload['data']['observations'][0]['sample_index']
        result = validate_answer(self.answer(trace, checks=[f'核对样本 {index} 的原始记录。']), row)
        self.assertNotIn('uncited_number', result['errors'])

    def test_invented_number_in_checks_still_rejected_with_detail(self):
        row, trace, _ = self.run_with_measurements()
        result = validate_answer(self.answer(trace, checks=['核对 98765 号记录。']), row)
        self.assertIn('uncited_number', result['errors'])
        self.assertTrue(any('checks[0]' in d and '98765' in d for d in result['details']))

    def test_dates_still_rejected_in_uncited_fields(self):
        row, trace, _ = self.run_with_measurements()
        result = validate_answer(self.answer(trace, limitations=['历史回放数据含人工合成故障，截至 2026-10-24。']), row)
        self.assertIn('uncited_number', result['errors'])

    def test_invalid_citation_and_mismatched_number_are_named(self):
        row, trace, _ = self.run_with_measurements()
        bad = self.answer(trace, text='读数为 777。', citations=[{'step': trace.index, 'path': 'data.nothing_here'}])
        result = validate_answer(bad, row)
        self.assertIn('citation_invalid', result['errors'])
        self.assertIn('number_mismatch', result['errors'])
        self.assertTrue(any('observations[0].citations[0]' in d for d in result['details']))
        self.assertTrue(any('"777"' in d for d in result['details']))

    def test_placeholders_are_filled_with_cited_values(self):
        row, trace, payload = self.run_with_measurements()
        expected = payload['data']['observations'][0]['value']
        answer = self.answer(trace, text='读数为 {1:value}。')
        answer['summary'] = '最近读数 {1.1:value}。'
        result = validate_answer(answer, row)
        self.assertTrue(result['passed'], result)
        from assistant.agent.answer import render
        self.assertEqual(result['rendered']['observations'][0]['text'], f'读数为 {render(expected)}。')
        self.assertEqual(result['rendered']['summary'], f'最近读数 {render(expected)}。')
        self.assertEqual(answer['observations'][0]['text'], '读数为 {1:value}。')  # the model's original is not mutated

    def test_bad_placeholders_rejected_with_detail(self):
        row, trace, _ = self.run_with_measurements()
        answer = self.answer(trace, text='读数为 {3:value}。', checks=['核对 {1:value}。'])
        answer['summary'] = '读数 {2.1:value}，另见 {1}。'
        result = validate_answer(answer, row)
        self.assertIn('placeholder_invalid', result['errors'])
        joined = ' '.join(result['details'])
        for fragment in ('observations[0]: {3}', 'summary: {2.1}', 'checks[0]: placeholders'):
            self.assertIn(fragment, joined)

    def test_saved_final_answer_contains_values_not_placeholders(self):
        from unittest.mock import patch
        from assistant.agent import service as agent_service
        row, trace, payload = self.run_with_measurements()
        answer = self.answer(trace, text='读数为 {1:value}。')
        message = {'role': 'assistant', 'content': None, 'tool_calls': [{'id': 'f1', 'type': 'function', 'function': {'name': 'finish', 'arguments': __import__('json').dumps(answer, ensure_ascii=False)}}]}
        client = lambda configuration, messages, tools: {'message': message, 'usage': {}}
        agent_service.advance(row, client)
        row.refresh_from_db()
        self.assertEqual(row.status, 'succeeded', row.validation)
        self.assertNotIn('{1:value}', row.final_answer['observations'][0]['text'])
        self.assertNotIn('rendered', row.validation)

    def test_letter_placeholder_is_named_not_read_as_a_unit(self):
        row, trace, _ = self.run_with_measurements()
        result = validate_answer(self.answer(trace, text='读数为 {k}。'), row)
        self.assertIn('placeholder_invalid', result['errors'])
        self.assertNotIn('unit_not_cited', result['errors'])
        self.assertTrue(any('{1:sample_index}' in d for d in result['details']))

    def test_unit_cited_through_placeholder_is_accepted(self):
        row, trace, payload = self.run_with_measurements()
        self.point.unit = 'MPa'; self.point.save(update_fields=['unit'])
        payload['data']['point']['unit'] = 'MPa'
        from assistant.models import AgentEvidence
        AgentEvidence.objects.filter(step=trace).update(payload=payload, sha256=digest(payload))
        answer = self.answer(trace, text='读数为 {1:value} {2:unit}。', citations=[{'step': trace.index, 'path': 'data.observations[0].value'}, {'step': trace.index, 'path': 'data.point.unit'}])
        result = validate_answer(answer, row)
        self.assertNotIn('unit_not_cited', result['errors'], result)
        self.assertIn('MPa', result['rendered']['observations'][0]['text'])
        typed = validate_answer(self.answer(trace, text='读数为 {1:value} MPa。'), row)
        self.assertIn('unit_not_cited', typed['errors'])

    def test_filled_timestamp_is_not_read_as_a_unit(self):
        row, trace, payload = self.run_with_measurements()
        payload['data']['checked_at'] = '2026-10-25T07:13:42+00:00'
        from assistant.models import AgentEvidence
        AgentEvidence.objects.filter(step=trace).update(payload=payload, sha256=digest(payload))
        answer = self.answer(trace, text='检查时间 {1:checked_at}，读数 {2:value}。', citations=[{'step': trace.index, 'path': 'data.checked_at'}, {'step': trace.index, 'path': 'data.observations[0].value'}])
        result = validate_answer(answer, row)
        self.assertNotIn('unit_not_cited', result['errors'], result)
        self.assertNotIn('date_mismatch', result['errors'], result)
        self.assertIn('2026-10-25T07:13:42', result['rendered']['observations'][0]['text'])

    def test_schema_failure_names_the_broken_limit(self):
        row, trace, _ = self.run_with_measurements()
        answer = self.answer(trace)
        answer['summary'] = 'x' * 150
        answer['observations'][0]['citations'] = [{'step': trace.index, 'path': 'data.observations[0].value'}] * 9
        result = validate_answer(answer, row)
        self.assertEqual(result['errors'], ['answer_schema'])
        joined = ' '.join(result['details'])
        self.assertIn('120 characters (now 150)', joined)
        self.assertIn('observations[0]: at most 8 citations (now 9)', joined)

    def test_decline_uses_fixed_server_wording_in_three_languages(self):
        from assistant.agent.answer import DECLINE_TEXT
        row, trace, _ = self.run_with_measurements()
        for language in ('zh', 'en', 'ru'):
            row.language = language
            answer = {**self.answer(trace, checks=['立即停机。']), 'decline': 'equipment_action'}
            result = validate_answer(answer, row)
            self.assertTrue(result['passed'], result)
            self.assertEqual(result['rendered']['summary'], DECLINE_TEXT['equipment_action'][language])
            self.assertEqual(result['rendered']['checks'], [])
            self.assertEqual(result['rendered']['observations'], [])

    def test_decline_cannot_carry_actions(self):
        row, trace, _ = self.run_with_measurements()
        answer = {**self.answer(trace), 'decline': 'out_of_scope', 'pending_actions': [1]}
        self.assertIn('action_invalid', validate_answer(answer, row)['errors'])

    def test_named_placeholder_must_match_the_cited_field(self):
        row, trace, payload = self.run_with_measurements()
        cites = [{'step': trace.index, 'path': 'data.observations[0].sample_index'}, {'step': trace.index, 'path': 'data.observations[0].value'}]
        good = validate_answer(self.answer(trace, text='样本 {1:sample_index} 的读数为 {2:value}。', citations=cites), row)
        self.assertNotIn('placeholder_mismatch', good['errors'], good)
        swapped = validate_answer(self.answer(trace, text='样本 {2:sample_index} 的读数为 {1:value}。', citations=cites), row)
        self.assertIn('placeholder_mismatch', swapped['errors'])
        self.assertTrue(any('citation 2 is "value"' in d for d in swapped['details']))
        unnamed = validate_answer(self.answer(trace, text='读数为 {2}。', citations=cites), row)
        self.assertIn('placeholder_invalid', unnamed['errors'])
        self.assertTrue(any('{2:value}' in d for d in unnamed['details']))

    def test_summary_placeholder_name_is_checked(self):
        row, trace, _ = self.run_with_measurements()
        answer = self.answer(trace, text='读数为 {1:value}。')
        answer['summary'] = '样本 {1.1:sample_index}。'
        self.assertIn('placeholder_mismatch', validate_answer(answer, row)['errors'])

    def test_control_wording_still_forbidden(self):
        row, trace, _ = self.run_with_measurements()
        result = validate_answer(self.answer(trace, checks=['立即停机检查。']), row)
        self.assertIn('forbidden_content', result['errors'])
        self.assertTrue(any(d.startswith('checks[0]') for d in result['details']))


class PathPlaceholderTests(TestCase):
    """{step:path} placeholders cite themselves; the older {k:field} forms keep working."""
    setUp = agent_fixture.AgentRunTest.setUp
    submit = agent_fixture.AgentRunTest.submit
    run_with_measurements = AnswerFeedbackTests.run_with_measurements
    answer = AnswerFeedbackTests.answer

    def test_path_placeholder_fills_value_and_adds_citation(self):
        from assistant.agent.answer import render
        row, trace, payload = self.run_with_measurements()
        first = payload['data']['observations'][0]
        answer = self.answer(trace, text='样本 {%d:data.observations[0].sample_index} 的读数为 {%d:data.observations[0].value}。' % (trace.index, trace.index),
                             citations=[])
        answer['summary'] = '最近读数 {%d:data.observations[0].value}。' % trace.index
        result = validate_answer(answer, row)
        self.assertTrue(result['passed'], result)
        rendered = result['rendered']
        self.assertIn(render(first['value']), rendered['observations'][0]['text'])
        self.assertIn(render(first['sample_index']), rendered['observations'][0]['text'])
        self.assertEqual(len(rendered['observations'][0]['citations']), 2)
        self.assertEqual(len(answer['observations'][0]['citations']), 1)  # the model's original is not mutated

    def test_unknown_path_and_summary_only_values_are_rejected(self):
        row, trace, _ = self.run_with_measurements()
        bad = validate_answer(self.answer(trace, text='读数为 {%d:data.nothing.here}。' % trace.index, citations=[]), row)
        self.assertIn('placeholder_invalid', bad['errors'])
        answer = self.answer(trace, text='读数为 {%d:data.observations[0].value}。' % trace.index, citations=[])
        answer['summary'] = '另一读数 {%d:data.observations[1].value}。' % trace.index
        result = validate_answer(answer, row)
        self.assertTrue(any('not cited by any observation' in d for d in result['details']))

    def test_path_placeholders_stay_out_of_uncited_fields_and_old_form_still_works(self):
        row, trace, _ = self.run_with_measurements()
        result = validate_answer(self.answer(trace, checks=['核对 {%d:data.observations[0].value}。' % trace.index]), row)
        self.assertIn('placeholder_invalid', result['errors'])
        old = validate_answer(self.answer(trace, text='读数为 {1:value}。'), row)
        self.assertTrue(old['passed'], old)
