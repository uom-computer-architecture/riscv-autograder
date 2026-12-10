<?php
/**
 * Grades an arbitrary answer against a named question, through the real Jobe
 * sandbox, and prints the mark.
 *
 *   docker compose exec -T docker-moodle-app \
 *       php /scripts/grade_submission.php "Synthetic register offset" /tmp/x.s
 *
 * validate_questions.php only ever submits the sample answer, so on its own it
 * cannot distinguish "grading works" from "grading passes everything". This is
 * the negative control: feed it a deliberately wrong submission and check the
 * mark drops. Use it whenever a change touches the harness or the template.
 */

define('CLI_SCRIPT', true);
require('/var/www/html/config.php');
require_once($CFG->libdir . '/questionlib.php');

\core\session\manager::set_user(get_admin());

if ($argc < 3) {
    fwrite(STDERR, "usage: grade_submission.php <question name> <answer file>\n");
    exit(2);
}
[$name, $answerfile] = [$argv[1], $argv[2]];

$rec = $DB->get_record('question', ['name' => $name], 'id', IGNORE_MULTIPLE);
if (!$rec) {
    fwrite(STDERR, "no question named '$name'\n");
    exit(1);
}
$answer = file_get_contents($answerfile);
if ($answer === false) {
    fwrite(STDERR, "cannot read $answerfile\n");
    exit(1);
}

$question = question_bank::load_question($rec->id);
$quba = question_engine::make_questions_usage_by_activity('qtype_coderunner', context_system::instance());
$quba->set_preferred_behaviour('deferredfeedback');
$slot = $quba->add_question($question, 1);
$quba->start_all_questions();
$quba->process_action($slot, ['answer' => $answer, '-submit' => 1]);
$quba->finish_all_questions();

$fraction = $quba->get_question_fraction($slot);
$state = $quba->get_question_state($slot);

printf("%s\n  mark      %.3f\n  state     %s\n", $name, $fraction, $state);
exit($fraction >= 1.0 ? 0 : 3);   // 3 = did not get full marks
