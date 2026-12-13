Online Testing Application
Project Description
The Online Testing Application is a client-server examination, practice, and classroom assessment platform designed to support teachers and students in conducting online examinations, managing homework assignments, practicing independently, and monitoring learning performance.
The application supports three user roles: Administrator, Teacher, and Student, each with distinct permissions and responsibilities.
1. Test Mode
Test Mode enables users to create and participate in shared online examination rooms.
Authenticated users with appropriate permissions can create examination rooms by specifying the examination name, question count, duration, topic and difficulty filters, difficulty distributions, participant capacity, and privacy settings.
Each room has a unique identifier and a lifecycle consisting of waiting, ongoing, and finished states.
Room privacy settings allow creators to control who can discover and join their examinations. Rooms can be configured as:
Public: Visible to eligible users and available for anyone meeting the joining requirements.
Private: Accessible only through an invitation or room access code.
Restricted: Accessible only to specifically authorized users, such as students belonging to a particular class.
Teachers can create examination rooms for their classes, while students can create personal practice-oriented or collaborative examination rooms if permitted by the system configuration.
Other authorized users can discover eligible rooms, view their information, and join before the examination begins. The room owner controls the examination's start and early termination.
When an examination starts, the server selects the required questions, assigns them to participants, establishes a shared deadline, and distributes the examination content. Each participant maintains an independent attempt, allowing them to select, modify, and submit answers without affecting other participants.
The server automatically saves answer changes, enforces the examination deadline, processes early submissions, and finalizes unfinished attempts when the deadline expires or the owner terminates the examination. Scores are calculated centrally and stored for future retrieval.
The room owner can view an overview of participant results, while each participant can access their own examination results and detailed answer review.
2. Practice Mode
Practice Mode allows students and other authorized users to independently generate and complete customizable practice examinations.
Users can configure the number of questions, select one or multiple topics, choose difficulty levels, specify difficulty distributions, and define an optional time limit.
The server generates an individual examination based on the selected configuration. Users complete the test through an interface shared with Test Mode, with support for answer modification, automatic saving, early submission, and timeout handling.
Upon completion, the application calculates and displays the user's score, correct and incorrect answers, unanswered questions, completion duration, and performance by topic and difficulty.
Practice attempts are saved and included in the user's examination history and statistics.
3. Account and Access Management
The application supports three distinct user roles: Administrator, Teacher, and Student.
Administrator
Administrators have system-wide management permissions and are responsible for:
Managing user accounts and assigning user roles.
Managing and moderating the question bank.
Creating, editing, and approving topics.
Reviewing and approving or rejecting questions and topics submitted by teachers.
Managing system-wide settings and configurations.
Viewing activity logs and monitoring application operations.
Managing reported or inappropriate content.
Teacher
Teachers are responsible for organizing classes, creating examinations, assigning homework, and contributing educational content.
Their capabilities include:
Creating and managing classes.
Adding or removing students from their classes.
Configuring class privacy and access permissions.
Creating examination rooms for their classes.
Assigning homework to one or multiple classes.
Setting homework deadlines and examination configurations.
Monitoring student participation and homework completion.
Viewing individual student results and class-wide performance.
Creating and submitting new questions and topics for administrator approval.
Teachers can manage only the classes they own or have been explicitly authorized to manage.
Student
Students can:
Join classes using invitations or access codes.
View their enrolled classes.
Participate in examinations assigned to their classes.
Complete assigned homework.
Take independent practice tests.
View their examination history and personal statistics.
Review completed attempts and correct answers when permitted.
View homework deadlines, submission statuses, and results.
Students cannot manage classes, approve questions, or modify examination configurations controlled by their teachers.
All protected operations are subject to server-side authorization checks.
4. Class and Homework Management
The application provides a classroom management system that allows teachers to organize students and distribute examinations or homework assignments.
Class creation and management
Only users with the Teacher role can create classes.
When creating a class, teachers specify:
Class name.
Class description.
Subject or course.
Class privacy settings.
Student enrollment method.
Optional class access code.
Teachers can invite students or allow them to join through an access code, depending on the class privacy configuration.
Recommended class privacy settings include:
Public: Discoverable by eligible users, who can request to join.
Private: Accessible only through teacher invitations or an authorized enrollment code.
Restricted: Enrollment is controlled entirely by the teacher through an explicit student list.
Teachers can view enrolled students, manage membership, update class information, and remove students when necessary.
Students can belong to multiple classes simultaneously.
Homework assignment
Teachers can create homework assignments and distribute them to one or multiple classes they manage.
Each homework assignment contains:
Assignment title.
Description and instructions.
Target class or classes.
Number of questions.
Selected topics and difficulty levels.
Time limit.
Available start time.
Submission deadline.
Optional attempt restrictions.
Result visibility settings.
Homework assignments are based on the application's question bank and use the same examination and scoring mechanisms as Test Mode and Practice Mode.
When a teacher publishes an assignment:
The server records the assignment and its configuration.
Eligible students receive a notification.
The assignment appears in their class homework list.
Students can access and complete it within the permitted period.
The server records each student's attempt and submission status.
The teacher can monitor completion and review student results.
Homework statuses include:
Upcoming.
Available.
In Progress.
Submitted.
Overdue.
Graded, where applicable.
The system automatically enforces assignment deadlines and prevents unauthorized submissions after the permitted period.
Teachers can view:
Total assigned students.
Number of students who have started.
Number of completed submissions.
Number of overdue or missing submissions.
Individual student scores.
Class average and score distribution.
Homework assignments are associated with their originating class and teacher, ensuring that students can access only assignments intended for them.
5. Question Bank Management
The application maintains a centralized question bank containing multiple-choice questions with four answer options and one correct answer.
Questions are classified by topic and difficulty, allowing users to customize examination content.
The question bank is managed collaboratively by administrators and teachers, with an approval workflow to maintain content quality.
Administrator responsibilities
Administrators have full question bank management permissions and can:
Create new questions.
Edit existing questions.
Delete or deactivate questions.
Create and manage topics.
Approve or reject questions submitted by teachers.
Approve or reject new topics submitted by teachers.
Review submitted content.
Search and filter questions.
Import questions from CSV.
View question usage statistics.
Teacher contributions
Teachers can contribute educational content by:
Creating new multiple-choice questions.
Providing four answer options and identifying the correct answer.
Assigning questions to existing topics.
Specifying question difficulty.
Adding explanations.
Proposing new topics when existing categories are insufficient.
Editing or withdrawing their pending submissions.
Teacher-created questions and topics must undergo administrator review before becoming available in the approved question bank.
The approval workflow consists of the following statuses:
Pending: Submitted and awaiting administrator review.
Approved: Accepted and available for authorized examination generation.
Rejected: Declined by the administrator, with feedback provided to the submitting teacher.
Revision Required: Returned to the teacher for modification and resubmission.
Only approved questions and topics can be used in examinations and practice tests.
Administrators can review submission details, provide comments, approve content, reject submissions, or request revisions.
Question structure
Each question contains:
Question ID.
Question content.
Four answer options.
Correct answer identifier.
Associated topic.
Difficulty level.
Optional explanation.
Approval status.
Creator information.
Creation and modification timestamps.
The system supports question versioning and historical snapshots to preserve the integrity of previously completed examinations. Changes to approved questions do not alter existing attempts or historical results.
6. Examination History and Performance Statistics
The system stores completed examination attempts, including their configurations, assigned questions, selected answers, scores, timestamps, and completion statuses.
Users can review their previous attempts, inspect detailed results, and filter their history by date, testing mode, topic, and performance.
Student statistics
Students have access to a personal statistics dashboard showing:
Total completed examinations.
Total completed homework assignments.
Average and highest scores.
Overall answer accuracy.
Score progression over time.
Performance by topic.
Performance by difficulty.
Comparison between Test Mode, Practice Mode, and homework performance.
Teacher statistics
Teachers have access to class-level and assignment-level analytics for classes they manage.
They can view:
Student participation rates.
Homework completion rates.
Average class scores.
Individual student performance.
Score distributions.
Topic-based performance.
Difficulty-based performance.
Performance comparisons across assignments.
Administrator statistics
Administrators can access system-wide statistics, including:
Total registered users by role.
Number of active classes.
Number of examination rooms.
Total completed attempts.
Question bank statistics.
Teacher contribution and approval statistics.
Overall application activity.
Graphical visualizations include score progression charts, bar charts for topic performance, difficulty comparisons, completion statistics, and score distributions.
All statistics are generated from actual persisted records and respect the access permissions of each user role.
7. Real-Time Communication and Synchronization
The application uses TCP sockets and a custom JSON-based protocol with newline-delimited message framing.
The server handles multiple simultaneous client connections through multithreading and manages shared examination resources through appropriate synchronization mechanisms.
In addition to request-response communication, the server supports asynchronous events to notify clients of:
Room updates.
Participant activity.
Examination start and termination.
Attempt finalization.
Session expiration.
New homework assignments.
Homework deadline notifications.
Class membership changes.
Question and topic approval status updates.
Teachers receive notifications when students join their classes, submit homework, or complete assigned examinations.
Students receive notifications when new homework is assigned, deadlines approach, and results become available.
Administrators receive notifications or can review pending teacher submissions through the question and topic approval interface.
The system implements reliable TCP stream handling, concurrent request processing, synchronized socket writes, server-authoritative deadlines, and persistent answer updates to ensure consistent application behavior.
8. Technology Stack
Server: C, POSIX TCP sockets, pthreads.
Client: Python, Tkinter, TCP sockets.
Application protocol: JSON, cJSON, newline-delimited framing.
Database: SQLite.
Security: libsodium.
Data visualization: Matplotlib.
Build and deployment: GCC, Makefile, Docker, Docker Compose.
9. Project Objectives
The project aims to demonstrate practical applications of Network Programming concepts through a complete multi-user client-server system.
It emphasizes TCP stream processing, concurrent client handling, application-layer protocol design, synchronization, authentication, session management, access control, database integration, and reliable communication.
Beyond the core networking requirements, the application provides a comprehensive educational testing environment with customizable examinations, classroom management, homework distribution, collaborative question bank development, administrator approval workflows, automatic scoring, persistent results, graphical analytics, and role-based user interfaces.

